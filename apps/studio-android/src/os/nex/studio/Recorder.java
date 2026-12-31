package os.nex.studio;

import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.ContentValues;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.graphics.Point;
import android.hardware.display.DisplayManager;
import android.hardware.display.VirtualDisplay;
import android.media.MediaRecorder;
import android.media.projection.MediaProjection;
import android.media.projection.MediaProjectionManager;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.ParcelFileDescriptor;
import android.os.SystemClock;
import android.provider.MediaStore;
import android.view.Display;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

/** Records while the user is in other apps. The notification with its stop button stays visible all the time. */
public class Recorder extends Service {
    static final String START = "start", STOP = "stop";
    private static final String CHANNEL = "recording";

    // Read by the window, all on the main thread.
    static boolean running;
    static String message;
    static Uri last;
    private static long began;

    private MediaProjection projection;
    private MediaRecorder recorder;
    private VirtualDisplay display;
    private ParcelFileDescriptor file;
    private Uri uri;
    private String name;
    private boolean started;

    static String time() {
        long s = (SystemClock.elapsedRealtime() - began) / 1000;
        return String.format(Locale.ROOT, "%02d:%02d:%02d", s / 3600, s / 60 % 60, s % 60);
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int id) {
        String action = intent == null ? null : intent.getAction();
        if (START.equals(action) && !running) begin(intent);
        else if (STOP.equals(action)) finish(null);
        else if (!running) stopSelf();
        return START_NOT_STICKY;
    }

    @SuppressWarnings("deprecation")
    private void begin(Intent intent) {
        boolean wanted = intent.getBooleanExtra("microphone", false);
        boolean voice = wanted && checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED;
        message = wanted && !voice ? getString(R.string.no_microphone) : null;
        try {
            int type = ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION;
            if (voice && Build.VERSION.SDK_INT >= 30) type |= ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE;
            startForeground(1, notification(), type);
            running = true;
            began = SystemClock.elapsedRealtime();

            Intent data = intent.getParcelableExtra("data");
            projection = ((MediaProjectionManager) getSystemService(MEDIA_PROJECTION_SERVICE)).getMediaProjection(intent.getIntExtra("result", 0), data);
            projection.registerCallback(new MediaProjection.Callback() {
                @Override
                public void onStop() {  // also when the user stops it in the status bar, or the phone is locked
                    finish(null);
                }
            }, new Handler(Looper.getMainLooper()));

            Point size = new Point();
            ((DisplayManager) getSystemService(DISPLAY_SERVICE)).getDisplay(Display.DEFAULT_DISPLAY).getRealSize(size);
            // At most Full HD, which every phone can encode; both sides must be multiples of 16 for some of them.
            double k = Math.min(1, Math.min(1920.0 / Math.max(size.x, size.y), 1088.0 / Math.min(size.x, size.y)));
            int w = (int) (size.x * k) / 16 * 16, h = (int) (size.y * k) / 16 * 16;

            name = "NEX " + new SimpleDateFormat("yyyy-MM-dd HH.mm.ss", Locale.ROOT).format(new Date()) + ".mp4";
            ContentValues v = new ContentValues();
            v.put(MediaStore.Video.Media.DISPLAY_NAME, name);
            v.put(MediaStore.Video.Media.MIME_TYPE, "video/mp4");
            v.put(MediaStore.Video.Media.RELATIVE_PATH, Environment.DIRECTORY_MOVIES + "/NEX Studio");
            v.put(MediaStore.Video.Media.IS_PENDING, 1);
            uri = getContentResolver().insert(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, v);
            file = getContentResolver().openFileDescriptor(uri, "rw");

            recorder = new MediaRecorder();
            if (voice) recorder.setAudioSource(MediaRecorder.AudioSource.MIC);
            recorder.setVideoSource(MediaRecorder.VideoSource.SURFACE);
            recorder.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4);
            recorder.setVideoEncoder(MediaRecorder.VideoEncoder.H264);
            recorder.setVideoSize(w, h);
            recorder.setVideoFrameRate(30);
            recorder.setVideoEncodingBitRate(Math.max(3000000, w * h * 4));
            if (voice) {
                recorder.setAudioEncoder(MediaRecorder.AudioEncoder.AAC);
                recorder.setAudioSamplingRate(48000);
                recorder.setAudioEncodingBitRate(160000);
            }
            recorder.setOutputFile(file.getFileDescriptor());
            recorder.setOnErrorListener((r, what, extra) -> finish("MediaRecorder " + what + "/" + extra));
            recorder.prepare();
            display = projection.createVirtualDisplay("NEX Studio", w, h, getResources().getDisplayMetrics().densityDpi,
                    DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR, recorder.getSurface(), null, null);
            recorder.start();
            started = true;
        } catch (Exception e) {
            android.util.Log.e("NexStudio", "start", e);
            finish(String.valueOf(e.getMessage()));
        }
    }

    /** Ends the recording once, whoever asks for it. */
    private void finish(String problem) {
        if (running) {
            running = false;
            if (started) {
                try {
                    recorder.stop();
                } catch (RuntimeException e) {  // stopped before the first picture came
                    if (problem == null) problem = "0 s";
                }
            }
            started = false;
            if (display != null) display.release();
            if (recorder != null) recorder.release();
            if (projection != null) projection.stop();
            try {
                if (file != null) file.close();
            } catch (java.io.IOException e) {
                problem = e.getMessage();
            }
            if (uri != null && problem == null) {
                ContentValues v = new ContentValues();
                v.put(MediaStore.Video.Media.IS_PENDING, 0);
                getContentResolver().update(uri, v, null, null);
                last = uri;
                message = getString(R.string.saved, name) + (message == null ? "" : "\n" + message);
            } else {
                if (uri != null) getContentResolver().delete(uri, null, null);  // only the unusable file of this recording
                message = getString(R.string.failed, problem);
            }
        }
        stopForeground(STOP_FOREGROUND_REMOVE);
        stopSelf();
    }

    @Override
    public void onDestroy() {
        finish(null);
        super.onDestroy();
    }

    private Notification notification() {
        getSystemService(NotificationManager.class).createNotificationChannel(
                new NotificationChannel(CHANNEL, getString(R.string.channel), NotificationManager.IMPORTANCE_LOW));
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class), PendingIntent.FLAG_IMMUTABLE);
        PendingIntent stop = PendingIntent.getService(this, 0, new Intent(this, Recorder.class).setAction(STOP), PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(this, CHANNEL).setSmallIcon(R.drawable.record).setContentTitle("NEX Studio")
                .setContentText(getString(R.string.channel)).setContentIntent(open).setUsesChronometer(true).setOngoing(true)
                .addAction(new Notification.Action.Builder(null, getString(R.string.stop), stop).build()).build();
    }
}
