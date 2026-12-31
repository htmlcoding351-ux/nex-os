package os.nex.tone;

import android.app.Activity;
import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioTrack;
import android.os.Bundle;

/** Stands for a game in the test of NEX Studio: plays a tone of 700 Hz while it is open. */
public class Tone extends Activity {
    private AudioTrack track;

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        short[] second = new short[48000];
        for (int i = 0; i < second.length; i++) second[i] = (short) (16000 * Math.sin(2 * Math.PI * 700 * i / 48000));
        track = new AudioTrack.Builder().setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_GAME).build())
                .setAudioFormat(new AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT).setSampleRate(48000).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
                .setTransferMode(AudioTrack.MODE_STATIC).setBufferSizeInBytes(96000).build();
        track.write(second, 0, second.length);
        track.setLoopPoints(0, second.length, -1);
        track.play();
    }

    @Override
    protected void onDestroy() {
        track.release();
        super.onDestroy();
    }
}
