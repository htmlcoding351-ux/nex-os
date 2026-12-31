package os.nex.studio;

import android.annotation.SuppressLint;
import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioPlaybackCaptureConfiguration;
import android.media.AudioRecord;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaFormat;
import android.media.MediaMuxer;
import android.media.MediaRecorder;
import android.media.projection.MediaProjection;
import android.os.Bundle;
import android.view.Surface;
import java.io.FileDescriptor;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.ArrayList;
import java.util.List;

/** Turns the pictures of a surface and the mixed sound into an MP4 file, a live stream or both. Pauses are cut out. */
class Encoder {
    private static final int RATE = 48000, CHUNK = 1024;  // sound pictures of AAC have 1024 samples

    private static class Sample {
        int track;
        ByteBuffer data;
        MediaCodec.BufferInfo info;
    }

    final Surface surface;
    private final MediaCodec video;
    private MediaCodec audio;
    private AudioRecord game, voice;
    private final float gameVolume, voiceVolume;
    private final MediaMuxer muxer;  // null: only live
    private final Live live;  // null: only a file
    private final int width, height, speed;
    private MediaFormat videoFormat, audioFormat;
    private final List<Sample> early = new ArrayList<>();  // what comes before the muxer knows both formats
    private final Thread videoThread, audioThread;
    private int videoTrack = -1, audioTrack = -1;
    private boolean muxing;
    private long first = -1, lastVideo = -1, lastAudio = -1;
    private int pictures;

    private volatile boolean stop;
    private volatile Exception problem;
    // In microseconds of System.nanoTime; guarded by this.
    private long pausedAt = -1, resumedAt = 0, cut = 0;
    private boolean needKey;

    @SuppressLint("MissingPermission")  // the service has checked it
    Encoder(FileDescriptor file, Live live, int w, int h, int fps, MediaProjection projection, boolean withGame, boolean withVoice, int gamePercent, int voicePercent) throws IOException {
        this.live = live;
        width = w;
        height = h;
        speed = fps;
        gameVolume = gamePercent / 100f;
        voiceVolume = voicePercent / 100f;
        MediaFormat f = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, w, h);
        f.setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface);
        // Twitch takes at most 6 Mbit/s, and a phone sends over the air.
        int live30 = Math.min(w, h) > 720 ? 4500000 : 3000000;
        f.setInteger(MediaFormat.KEY_BIT_RATE, live != null ? (fps > 30 ? live30 * 4 / 3 : live30) : Math.max(3000000, w * h * (fps > 30 ? 6 : 4)));
        if (live != null) f.setInteger(MediaFormat.KEY_BITRATE_MODE, MediaCodecInfo.EncoderCapabilities.BITRATE_MODE_CBR);
        f.setInteger(MediaFormat.KEY_FRAME_RATE, fps);
        f.setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 2);
        f.setLong(MediaFormat.KEY_REPEAT_PREVIOUS_FRAME_AFTER, 100000);  // a screen that stands still sends nothing
        video = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_VIDEO_AVC);
        video.configure(f, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
        surface = video.createInputSurface();
        video.start();

        int buffer = Math.max(RATE / 2, 4 * AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_STEREO, AudioFormat.ENCODING_PCM_16BIT));
        AudioFormat sound = new AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT).setSampleRate(RATE).setChannelMask(AudioFormat.CHANNEL_IN_STEREO).build();
        if (withGame) {
            AudioPlaybackCaptureConfiguration what = new AudioPlaybackCaptureConfiguration.Builder(projection).addMatchingUsage(AudioAttributes.USAGE_MEDIA)
                    .addMatchingUsage(AudioAttributes.USAGE_GAME).addMatchingUsage(AudioAttributes.USAGE_UNKNOWN).build();
            game = started(new AudioRecord.Builder().setAudioFormat(sound).setBufferSizeInBytes(buffer).setAudioPlaybackCaptureConfig(what));
        }
        if (withVoice) voice = started(new AudioRecord.Builder().setAudioFormat(sound).setBufferSizeInBytes(buffer).setAudioSource(MediaRecorder.AudioSource.MIC));
        if (hasSound() || live != null) {  // the services want a sound track, so a silent one if need be
            MediaFormat a = MediaFormat.createAudioFormat(MediaFormat.MIMETYPE_AUDIO_AAC, RATE, 2);
            a.setInteger(MediaFormat.KEY_AAC_PROFILE, MediaCodecInfo.CodecProfileLevel.AACObjectLC);
            a.setInteger(MediaFormat.KEY_BIT_RATE, 160000);
            audio = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_AUDIO_AAC);
            audio.configure(a, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
            audio.start();
        }
        muxer = file == null ? null : new MediaMuxer(file, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4);
        videoThread = new Thread(() -> guard(this::videoLoop), "video");
        audioThread = new Thread(() -> guard(this::audioLoop), "audio");
        videoThread.start();
        if (audio != null) audioThread.start();
    }

    boolean hasSound() {
        return game != null || voice != null;
    }

    private static AudioRecord started(AudioRecord.Builder b) {
        for (int i = 0; i < 5; i++) {  // right after the permission the sound service of Android is sometimes not ready
            if (i > 0) android.os.SystemClock.sleep(200);
            try {
                AudioRecord r = b.build();
                r.startRecording();
                if (r.getRecordingState() == AudioRecord.RECORDSTATE_RECORDING) return r;
                r.release();
            } catch (RuntimeException e) {
                android.util.Log.w("NexStudio", "sound, try " + (i + 1), e);
            }
        }
        return null;
    }

    private interface Work {
        void run() throws Exception;
    }

    private void guard(Work work) {
        try {
            work.run();
        } catch (Exception e) {
            android.util.Log.e("NexStudio", "encoder", e);
            problem = e;
        }
    }

    Exception problem() {
        return problem;
    }

    private static long now() {
        return System.nanoTime() / 1000;
    }

    synchronized void pause(boolean on) {
        if (on && pausedAt < 0) {
            pausedAt = now();
        } else if (!on && pausedAt >= 0) {
            resumedAt = now();
            cut += resumedAt - pausedAt;
            pausedAt = -1;
            needKey = true;  // a video can only go on with a whole picture
            wantKey();
        }
    }

    void wantKey() {
        try {
            Bundle b = new Bundle();
            b.putInt(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0);
            video.setParameters(b);
        } catch (IllegalStateException e) {
            // it has just ended
        }
    }

    private void videoLoop() {
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        while (true) {
            int i = video.dequeueOutputBuffer(info, 50000);
            if (i == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                format(true, video.getOutputFormat());
            } else if (i >= 0) {
                if (info.size > 0 && (info.flags & MediaCodec.BUFFER_FLAG_CODEC_CONFIG) == 0) sample(true, video.getOutputBuffer(i), info);
                video.releaseOutputBuffer(i, false);
                if ((info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) return;
            }
        }
    }

    private void audioLoop() {
        short[] a = new short[CHUNK * 2], b = new short[CHUNK * 2];
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        long time = now();
        boolean ended = false;
        while (true) {
            boolean last = stop;
            int n = 0;
            if (game != null) n = game.read(a, 0, a.length);
            if (voice != null) n = Math.max(n, voice.read(b, 0, b.length));
            if (!hasSound()) {
                n = a.length;
                long ahead = time + CHUNK * 1000000L / RATE - now();
                if (ahead > 0) android.os.SystemClock.sleep(ahead / 1000 + 1);
            }
            if (n <= 0 && !last) throw new IllegalStateException("sound " + n);
            int in = ended ? -1 : audio.dequeueInputBuffer(20000);
            if (in >= 0) {
                ByteBuffer to = audio.getInputBuffer(in).order(ByteOrder.nativeOrder());
                for (int i = 0; i < a.length; i++) {
                    float v = (game != null ? a[i] * gameVolume : 0) + (voice != null ? b[i] * voiceVolume : 0);
                    to.putShort((short) Math.max(-32768, Math.min(32767, v)));
                }
                long real = now() - CHUNK * 1000000L / RATE;
                if (real - time > 150000) time = real;  // the sound was interrupted; the time never goes back
                audio.queueInputBuffer(in, 0, a.length * 2, time, last ? MediaCodec.BUFFER_FLAG_END_OF_STREAM : 0);
                ended = last;
            }
            time += CHUNK * 1000000L / RATE;
            int i;
            while ((i = audio.dequeueOutputBuffer(info, ended ? 200000 : 0)) != MediaCodec.INFO_TRY_AGAIN_LATER) {
                if (i == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                    format(false, audio.getOutputFormat());
                } else if (i >= 0) {
                    if (info.size > 0 && (info.flags & MediaCodec.BUFFER_FLAG_CODEC_CONFIG) == 0) sample(false, audio.getOutputBuffer(i), info);
                    audio.releaseOutputBuffer(i, false);
                    if ((info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) return;
                }
            }
            if (ended) return;
        }
    }

    private synchronized void format(boolean isVideo, MediaFormat f) {
        if (isVideo) videoFormat = f;
        else audioFormat = f;
        if (videoFormat == null || (audio != null && audioFormat == null)) return;
        if (muxer != null) {
            videoTrack = muxer.addTrack(videoFormat);
            if (audio != null) audioTrack = muxer.addTrack(audioFormat);
            muxer.start();
        }
        if (live != null) live.start(bytes(videoFormat, "csd-0"), bytes(videoFormat, "csd-1"), bytes(audioFormat, "csd-0"), width, height, speed);
        muxing = true;
        for (Sample s : early) out(s.track == 0, s.data, s.info);
        early.clear();
    }

    private static byte[] bytes(MediaFormat f, String key) {
        ByteBuffer from = f.getByteBuffer(key).duplicate();
        byte[] b = new byte[from.remaining()];
        from.get(b);
        return b;
    }

    private void out(boolean isVideo, ByteBuffer data, MediaCodec.BufferInfo i) {
        if (muxer != null) muxer.writeSampleData(isVideo ? videoTrack : audioTrack, data, i);
        if (live == null) return;
        ByteBuffer part = data.duplicate();
        part.limit(i.offset + i.size).position(i.offset);
        if (isVideo) live.picture(part, i.presentationTimeUs, (i.flags & MediaCodec.BUFFER_FLAG_KEY_FRAME) != 0);
        else live.sound(part, i.presentationTimeUs);
    }

    private synchronized void sample(boolean isVideo, ByteBuffer data, MediaCodec.BufferInfo info) {
        long t = info.presentationTimeUs;
        if (pausedAt >= 0 && t >= pausedAt) return;
        if (t < resumedAt && cut > 0) return;
        boolean key = (info.flags & MediaCodec.BUFFER_FLAG_KEY_FRAME) != 0;
        if (isVideo && needKey) {
            if (!key) return;
            needKey = false;
        }
        if (first < 0) {
            if (!isVideo) return;  // the video begins with a picture
            first = t;
        }
        t = Math.max(0, t - first - cut);
        if (isVideo) {
            t = Math.max(t, lastVideo + 1000);  // the MP4 writer of some phones does not take two pictures at one time
            lastVideo = t;
            pictures++;
        } else {
            if (lastAudio >= 0 && t < lastAudio + 10000) return;
            lastAudio = t;
        }
        MediaCodec.BufferInfo i = new MediaCodec.BufferInfo();
        if (muxing) {
            i.set(info.offset, info.size, t, info.flags & MediaCodec.BUFFER_FLAG_KEY_FRAME);
            out(isVideo, data, i);
        } else {
            Sample s = new Sample();
            s.track = isVideo ? 0 : 1;
            s.data = ByteBuffer.allocate(info.size);
            data.position(info.offset).limit(info.offset + info.size);
            s.data.put(data).flip();
            i.set(0, info.size, t, info.flags & MediaCodec.BUFFER_FLAG_KEY_FRAME);
            s.info = i;
            early.add(s);
        }
    }

    /** Returns null when the file is good. */
    String finish() {
        stop = true;
        try {
            video.signalEndOfInputStream();
            videoThread.join(5000);
            if (audio != null) audioThread.join(5000);
        } catch (IllegalStateException | InterruptedException e) {
            problem = e;
        }
        String result = problem == null ? null : String.valueOf(problem.getMessage());
        synchronized (this) {
            if (!muxing && result == null) result = "0 s";
            try {
                if (muxing && muxer != null) muxer.stop();
            } catch (IllegalStateException e) {
                if (result == null) result = String.valueOf(e.getMessage());
            }
            muxing = false;
        }
        for (AudioRecord r : new AudioRecord[] {game, voice}) if (r != null) r.release();
        if (audio != null) audio.release();
        video.release();
        surface.release();
        try {
            if (muxer != null) muxer.release();
        } catch (IllegalStateException e) {  // it could not write the end of the file
            if (result == null) result = String.valueOf(e.getMessage());
        }
        return result;
    }
}
