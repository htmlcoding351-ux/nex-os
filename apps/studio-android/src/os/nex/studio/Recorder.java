package os.nex.studio;

import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.ContentValues;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.graphics.Point;
import android.hardware.display.DisplayManager;
import android.hardware.display.VirtualDisplay;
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
import android.provider.Settings;
import android.view.Display;
import android.widget.Toast;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

/** Records while the user is in other apps. The notification with its buttons stays visible all the time. */
public class Recorder extends Service {
    static final String START = "start", STOP = "stop", PAUSE = "pause";
    private static final String CHANNEL = "recording";

    // Read by the window, all on the main thread.
    static boolean running, starting, paused, live;
    static Live stream;  // null: only a recording
    static final String[] SERVERS = {"rtmps://a.rtmps.youtube.com:443/live2", "rtmps://ingest.global-contribute.live-video.net:443/app"};
    static final String[] SERVICES = {"youtube", "twitch", "own"};
    static String message;
    static Uri last;
    private static long began, pausedAt, pausedFor;

    private final Handler main = new Handler(Looper.getMainLooper());
    private MediaProjection projection;
    private Encoder encoder;
    private Overlay overlay;
    private VirtualDisplay display;
    private ParcelFileDescriptor file;
    private Uri uri;
    private String name, note;

    static String time() {
        long s = ((paused ? pausedAt : SystemClock.elapsedRealtime()) - began - pausedFor) / 1000;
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
        else if (PAUSE.equals(action) && running && !starting && !live) pause();  // viewers would only see a stream that hangs
        else if (!running) stopSelf();
        return START_NOT_STICKY;
    }

    private boolean allowed(String permission) {
        return checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED;
    }

    @SuppressWarnings("deprecation")
    private void begin(Intent intent) {
        SharedPreferences s = getSharedPreferences("settings", MODE_PRIVATE);
        String text = s.getString("text", "");
        boolean sound = allowed(Manifest.permission.RECORD_AUDIO), top = Settings.canDrawOverlays(this);
        boolean game = sound && s.getBoolean("game", true), voice = sound && s.getBoolean("microphone", false);
        boolean camera = s.getBoolean("camera", false) && top && allowed(Manifest.permission.CAMERA);
        note = "";
        if (!sound && (s.getBoolean("game", true) || s.getBoolean("microphone", false))) note += "\n" + getString(R.string.no_sound);
        if (s.getBoolean("camera", false) && !camera) note += "\n" + getString(R.string.no_camera);
        message = null;
        try {
            running = starting = true;
            paused = false;
            live = intent.getBooleanExtra("live", false);
            stream = null;
            int type = ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION;
            if (Build.VERSION.SDK_INT >= 30) {
                // Also for the sound of other apps: a permission "only while using the app" ends with the window otherwise.
                if (voice || game) type |= ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE;
                if (camera) type |= ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA;
            }
            startForeground(1, notification(), type);
            Intent data = intent.getParcelableExtra("data");
            projection = ((MediaProjectionManager) getSystemService(MEDIA_PROJECTION_SERVICE)).getMediaProjection(intent.getIntExtra("result", 0), data);
            projection.registerCallback(new MediaProjection.Callback() {
                @Override
                public void onStop() {  // also when the user stops it in the status bar
                    finish(null);
                }
            }, main);
            overlay = new Overlay(this);
            if (camera) overlay.camera();
            if (top && !text.isEmpty()) overlay.text(text);
            int wait = s.getBoolean("countdown", false) ? 3 : 0;
            for (int i = 0; i < wait; i++) {
                int left = wait - i;
                main.postDelayed(() -> {
                    if (running) Toast.makeText(this, String.valueOf(left), Toast.LENGTH_SHORT).show();
                }, i * 1000L);
            }
            main.postDelayed(() -> record(s, game, voice), wait * 1000L);
        } catch (RuntimeException e) {
            android.util.Log.e("NexStudio", "start", e);
            finish(String.valueOf(e.getMessage()));
        }
    }

    @SuppressWarnings("deprecation")
    private void record(SharedPreferences s, boolean game, boolean voice) {
        if (!running || !starting) return;
        try {
            Point size = new Point();
            ((DisplayManager) getSystemService(DISPLAY_SERVICE)).getDisplay(Display.DEFAULT_DISPLAY).getRealSize(size);
            // The short side as chosen, the long side at most 1920; multiples of 16, which some phones want.
            double k = Math.min(1, Math.min(1920.0 / Math.max(size.x, size.y), (s.getInt("size", 1080) == 720 ? 720.0 : 1088.0) / Math.min(size.x, size.y)));
            int w = (int) (size.x * k) / 16 * 16, h = (int) (size.y * k) / 16 * 16;

            if (live) {
                int service = Math.max(0, Math.min(2, s.getInt("service", 0)));
                stream = new Live(service < 2 ? SERVERS[service] : s.getString("server", ""), Keys.get(this, SERVICES[service]), () -> {
                    if (encoder != null) encoder.wantKey();
                });
            }
            boolean keep = !live || s.getBoolean("keep", true);
            name = "NEX " + new SimpleDateFormat("yyyy-MM-dd HH.mm.ss", Locale.ROOT).format(new Date()) + ".mp4";
            ContentValues v = new ContentValues();
            v.put(MediaStore.Video.Media.DISPLAY_NAME, name);
            v.put(MediaStore.Video.Media.MIME_TYPE, "video/mp4");
            v.put(MediaStore.Video.Media.RELATIVE_PATH, Environment.DIRECTORY_MOVIES + "/NEX Studio");
            v.put(MediaStore.Video.Media.IS_PENDING, 1);
            if (keep) uri = getContentResolver().insert(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, v);
            if (keep) file = getContentResolver().openFileDescriptor(uri, "rw");
            encoder = new Encoder(keep ? file.getFileDescriptor() : null, stream, w, h, s.getInt("speed", 30), projection, game, voice, s.getInt("gameVolume", 100), s.getInt("voiceVolume", 100));
            if ((game || voice) && !encoder.hasSound()) note += "\n" + getString(R.string.no_sound);
            display = projection.createVirtualDisplay("NEX Studio", w, h, getResources().getDisplayMetrics().densityDpi,
                    DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR, encoder.surface, null, null);
            began = SystemClock.elapsedRealtime();
            android.util.Log.i("NexStudio", "recording");
            pausedFor = 0;
            starting = false;
            getSystemService(NotificationManager.class).notify(1, notification());
            main.postDelayed(watch, 1000);
        } catch (Exception e) {
            android.util.Log.e("NexStudio", "record", e);
            finish(String.valueOf(e.getMessage()));
        }
    }

    /** Ends at once when the encoder has failed, for example because the memory of the phone is full. */
    private final Runnable watch = new Runnable() {
        @Override
        public void run() {
            if (!running || encoder == null) return;
            if (encoder.problem() != null) finish(String.valueOf(encoder.problem().getMessage()));
            else if (stream != null && stream.state == Live.FAILED) finish(null);
            else main.postDelayed(this, 1000);
        }
    };

    private void pause() {
        paused = !paused;
        android.util.Log.i("NexStudio", paused ? "paused" : "continued");
        if (paused) {
            pausedAt = SystemClock.elapsedRealtime();
            encoder.pause(true);
            display.setSurface(null);
        } else {
            pausedFor += SystemClock.elapsedRealtime() - pausedAt;
            encoder.pause(false);
            display.setSurface(encoder.surface);  // sends a fresh picture at once
        }
        getSystemService(NotificationManager.class).notify(1, notification());
    }

    /** Ends the recording once, whoever asks for it. */
    private void finish(String problem) {
        if (running) {
            running = starting = false;
            main.removeCallbacksAndMessages(null);
            if (overlay != null) {
                if (overlay.cameraFailed) note += "\n" + getString(R.string.no_camera);
                overlay.close();
            }
            android.util.Log.i("NexStudio", "stopped");
            if (encoder != null) {
                String p = encoder.finish();
                if (problem == null) problem = p;
            } else if (problem == null) {
                problem = "0 s";
            }
            String ended = null;
            if (stream != null) {
                stream.finish();
                ended = stream.state == Live.FAILED ? getString(R.string.live_failed, stream.reason) : getString(R.string.live_ended);
                android.util.Log.i("NexStudio", "live ended, state " + stream.state);
            }
            if (display != null) display.release();
            if (projection != null) projection.stop();
            try {
                if (file != null) file.close();
            } catch (java.io.IOException e) {
                problem = e.getMessage();
            }
            if (uri == null && problem == null && ended != null) {
                message = ended + note;
            } else if (uri != null && problem == null) {
                ContentValues v = new ContentValues();
                v.put(MediaStore.Video.Media.IS_PENDING, 0);
                getContentResolver().update(uri, v, null, null);
                last = uri;
                message = (ended == null ? "" : ended + "\n") + getString(R.string.saved, name) + note;
            } else {
                if (uri != null) getContentResolver().delete(uri, null, null);  // only the unusable file of this recording
                message = getString(R.string.failed, problem);
                android.util.Log.e("NexStudio", "failed: " + problem);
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

    private PendingIntent action(int id, String what) {
        return PendingIntent.getService(this, id, new Intent(this, Recorder.class).setAction(what), PendingIntent.FLAG_IMMUTABLE);
    }

    private Notification notification() {
        getSystemService(NotificationManager.class).createNotificationChannel(
                new NotificationChannel(CHANNEL, getString(R.string.channel), NotificationManager.IMPORTANCE_LOW));
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class), PendingIntent.FLAG_IMMUTABLE);
        Notification.Builder b = new Notification.Builder(this, CHANNEL).setSmallIcon(R.drawable.record).setContentTitle("NEX Studio")
                .setContentText(starting ? getString(R.string.starting) : paused ? getString(R.string.paused, time()) : getString(live ? R.string.live_now : R.string.channel))
                .setContentIntent(open).setOngoing(true).setOnlyAlertOnce(true)
                .addAction(new Notification.Action.Builder(null, getString(R.string.stop), action(1, STOP)).build());
        if (!starting && !live) {
            b.addAction(new Notification.Action.Builder(null, getString(paused ? R.string.go_on : R.string.pause), action(2, PAUSE)).build());
        }
        if (Build.VERSION.SDK_INT >= 31) b.setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE);
        return b.build();
    }
}
