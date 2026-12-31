package os.nex.studio;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.ContentUris;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.media.projection.MediaProjectionManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.provider.MediaStore;
import android.provider.Settings;
import android.text.InputFilter;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.RadioButton;
import android.widget.RadioGroup;
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.TextView;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/** The only screen: what is recorded, a big button, and the videos that were made. */
public class MainActivity extends Activity {
    private static final int ASK_SCREEN = 1, ASK_PERMISSIONS = 2;
    private static final int BACK = 0xFF050816, CARD = 0xFF111827, CYAN = 0xFF00E5FF, RED = 0xFFEF4444, WHITE = 0xFFF8FAFC, GREY = 0xFF94A3B8;

    private final Handler clock = new Handler(Looper.getMainLooper());
    private CheckBox game, microphone, camera, countdown;
    private SeekBar gameVolume, voiceVolume;
    private EditText label, server, streamKey;
    private RadioGroup size, speed, service;
    private CheckBox keep;
    private boolean goLive;
    private ScrollView scroll;
    private long sentBefore, sentAt;
    private double rate;
    private SharedPreferences saved;
    private Button record, pause, live, forget;
    private LinearLayout list;
    private Uri listed;
    private TextView state;

    @Override
    protected void onCreate(Bundle old) {
        super.onCreate(old);
        saved = getSharedPreferences("settings", MODE_PRIVATE);
        int gap = dp(20);
        LinearLayout column = new LinearLayout(this);
        column.setOrientation(LinearLayout.VERTICAL);
        column.setPadding(gap, gap * 2, gap, gap);

        TextView title = text("NEX Studio", 30, WHITE);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        column.addView(title);
        column.addView(text(getString(R.string.intro), 16, GREY), spaced(8));

        record = button(CYAN, BACK, 22, 72);
        record.setOnClickListener(v -> toggle());
        column.addView(record, spaced(20));
        live = button(CARD, WHITE, 18, 60);
        live.setOnClickListener(v -> askLive());
        column.addView(live, spaced(12));
        pause = button(CARD, WHITE, 16, 52);
        pause.setOnClickListener(v -> startService(new Intent(this, Recorder.class).setAction(Recorder.PAUSE)));
        column.addView(pause, spaced(12));
        state = text("", 16, WHITE);
        column.addView(state, spaced(16));

        column.addView(heading(R.string.sound), spaced(24));
        game = box(column, R.string.game, "game", true);
        gameVolume = volume(column, "gameVolume");
        column.addView(text(getString(R.string.game_note), 14, GREY));
        microphone = box(column, R.string.microphone, "microphone", false);
        voiceVolume = volume(column, "voiceVolume");

        column.addView(heading(R.string.picture), spaced(24));
        camera = box(column, R.string.camera, "camera", false);
        label = field(R.string.text_hint, 80, saved.getString("text", ""));
        column.addView(label);

        column.addView(heading(R.string.quality), spaced(24));
        size = choice(column, "size", new int[] {720, 1080}, "p", 1080);
        speed = choice(column, "speed", new int[] {30, 60}, " fps", 30);
        countdown = box(column, R.string.countdown, "countdown", false);

        column.addView(heading(R.string.live_title), spaced(24));
        service = choice(column, "service", new int[] {0, 1, 2}, "", 0);
        String[] names = {"YouTube", "Twitch", getString(R.string.service_own)};
        for (int i = 0; i < 3; i++) ((RadioButton) service.getChildAt(i)).setText(names[i]);
        service.setOnCheckedChangeListener((g, id) -> {
            streamKey.setText("");
            showKey();
        });
        server = field(R.string.server_hint, 200, saved.getString("server", ""));
        server.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        column.addView(server);
        streamKey = field(R.string.key_hint, 300, "");
        streamKey.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        streamKey.setTypeface(Typeface.DEFAULT);
        streamKey.setSaveEnabled(false);
        streamKey.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        column.addView(streamKey);
        forget = button(CARD, WHITE, 15, 48);
        forget.setText(R.string.key_forget);
        forget.setOnClickListener(v -> {
            Keys.forget(this, Recorder.SERVICES[service.getCheckedRadioButtonId()]);
            showKey();
        });
        column.addView(forget, spaced(8));
        column.addView(text(getString(R.string.key_help), 14, GREY), spaced(8));
        keep = box(column, R.string.keep, "keep", true);
        showKey();

        column.addView(heading(R.string.videos), spaced(24));
        list = new LinearLayout(this);
        list.setOrientation(LinearLayout.VERTICAL);
        column.addView(list);

        scroll = new ScrollView(this);
        scroll.setBackgroundColor(BACK);
        scroll.addView(column);
        setContentView(scroll);
    }

    @Override
    protected void onResume() {
        super.onResume();
        showVideos();
        clock.post(tick);
    }

    @Override
    protected void onPause() {
        clock.removeCallbacks(tick);
        save();
        super.onPause();
    }

    private final Runnable tick = new Runnable() {
        @Override
        public void run() {
            show();
            clock.postDelayed(this, 300);
        }
    };
    private String shown = "";

    private void show() {
        boolean on = Recorder.running;
        String now = on ? Recorder.starting ? getString(R.string.starting) : Recorder.live ? liveState() : getString(Recorder.paused ? R.string.paused : R.string.recording, Recorder.time())
                : Recorder.message != null ? Recorder.message : getString(R.string.ready);
        if (now.equals(shown)) return;  // a screen reader would be told about every change
        shown = now;
        record.setText(!on ? R.string.record : Recorder.live ? R.string.end_live : R.string.stop);
        live.setText(R.string.go_live);
        live.setVisibility(on ? View.GONE : View.VISIBLE);
        record.setTextColor(on ? WHITE : BACK);
        ((GradientDrawable) record.getBackground()).setColor(on ? RED : CYAN);
        pause.setVisibility(on && !Recorder.starting && !Recorder.live ? View.VISIBLE : View.GONE);
        pause.setText(Recorder.paused ? R.string.go_on : R.string.pause);
        for (View v : new View[] {game, microphone, camera, countdown, label, gameVolume, voiceVolume, server, streamKey, forget, keep}) v.setEnabled(!on);
        for (RadioGroup g : new RadioGroup[] {size, speed, service}) for (int i = 0; i < g.getChildCount(); i++) g.getChildAt(i).setEnabled(!on);
        if (Recorder.last != listed) showVideos();
        state.setText(now);
    }

    private String liveState() {
        Live l = Recorder.stream;
        if (l == null || l.state == Live.CONNECTING) return getString(R.string.live_connecting);
        if (l.state != Live.ON) return getString(R.string.live_again, l.reason);
        long now = SystemClock.elapsedRealtime();
        if (now - sentAt > 2000) {
            rate = l.sent < sentBefore ? 0 : (l.sent - sentBefore) * 8 / 1000.0 / (now - sentAt);
            sentBefore = l.sent;
            sentAt = now;
        }
        return getString(R.string.live_on, Recorder.time(), rate);
    }

    private void showKey() {
        int s = service.getCheckedRadioButtonId();
        boolean has = Keys.has(this, Recorder.SERVICES[s]);
        server.setVisibility(s == 2 ? View.VISIBLE : View.GONE);
        streamKey.setHint(has ? R.string.key_saved : R.string.key_hint);
        forget.setVisibility(has ? View.VISIBLE : View.GONE);
    }

    /** Nothing goes to the internet before this question is answered. */
    private void askLive() {
        int s = service.getCheckedRadioButtonId();
        String typed = streamKey.getText().toString().trim(), address = s < 2 ? Recorder.SERVERS[s] : server.getText().toString().trim();
        try {
            new Rtmp(address, "");
        } catch (java.io.IOException e) {
            Recorder.message = getString(R.string.server_missing);
            scroll.scrollTo(0, 0);
            return;
        }
        if (!typed.isEmpty()) {
            try {
                Keys.put(this, Recorder.SERVICES[s], typed);
            } catch (java.security.GeneralSecurityException | java.io.IOException e) {
                Recorder.message = String.valueOf(e.getMessage());
                return;
            }
            streamKey.setText("");
            showKey();
        }
        if (!Keys.has(this, Recorder.SERVICES[s])) {
            Recorder.message = getString(R.string.key_missing);
            scroll.scrollTo(0, 0);
            return;
        }
        int megabits = size.getCheckedRadioButtonId() > 720 ? 45 : 30;  // in tenths, as in Encoder
        if (speed.getCheckedRadioButtonId() > 30) megabits = megabits * 4 / 3;
        String ask = getString(R.string.live_ask, s < 2 ? ((RadioButton) service.getChildAt(s)).getText() : address, megabits * 60 / 80 + 1);
        if (address.toLowerCase(Locale.ROOT).startsWith("rtmp:")) ask += "\n\n" + getString(R.string.unsafe);
        new AlertDialog.Builder(this).setMessage(ask).setNegativeButton(R.string.cancel, null).setPositiveButton(R.string.go_live, (d, w) -> {
            goLive = true;
            prepare();
        }).show();
    }

    private void toggle() {
        if (Recorder.running) {
            startService(new Intent(this, Recorder.class).setAction(Recorder.STOP));
            return;
        }
        goLive = false;
        prepare();
    }

    private void prepare() {
        List<String> ask = new ArrayList<>();
        save();
        // A window on top of other apps carries the camera and the text; only the settings can allow it.
        if ((camera.isChecked() || label.length() > 0) && !Settings.canDrawOverlays(this)) {
            Recorder.message = getString(R.string.overlay);
            startActivity(new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:" + getPackageName())));
            return;
        }
        if (camera.isChecked() && !allowed(Manifest.permission.CAMERA)) ask.add(Manifest.permission.CAMERA);
        // Android wants the permission of the microphone also for the sound of other apps.
        if ((microphone.isChecked() || game.isChecked()) && !allowed(Manifest.permission.RECORD_AUDIO)) ask.add(Manifest.permission.RECORD_AUDIO);
        if (Build.VERSION.SDK_INT >= 33 && !allowed(Manifest.permission.POST_NOTIFICATIONS)) ask.add(Manifest.permission.POST_NOTIFICATIONS);
        if (ask.isEmpty()) askScreen();
        else requestPermissions(ask.toArray(new String[0]), ASK_PERMISSIONS);
    }

    private boolean allowed(String permission) {
        return checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED;
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] names, int[] results) {
        // Without them the screen can still be recorded, so go on; Android remembers a "no".
        if (code == ASK_PERMISSIONS && names.length > 0) askScreen();
    }

    /** Android itself asks before every recording; this cannot and should not be skipped. */
    private void askScreen() {
        startActivityForResult(((MediaProjectionManager) getSystemService(MEDIA_PROJECTION_SERVICE)).createScreenCaptureIntent(), ASK_SCREEN);
    }

    @Override
    protected void onActivityResult(int code, int result, Intent data) {
        if (code != ASK_SCREEN) return;
        if (result != RESULT_OK || data == null) {
            Recorder.message = getString(R.string.denied);
            return;
        }
        startForegroundService(new Intent(this, Recorder.class).setAction(Recorder.START).putExtra("result", result).putExtra("data", data).putExtra("live", goLive));
        scroll.scrollTo(0, 0);  // to what it says now
        goLive = false;
    }

    private void save() {
        saved.edit().putBoolean("game", game.isChecked()).putBoolean("microphone", microphone.isChecked()).putBoolean("camera", camera.isChecked())
                .putBoolean("countdown", countdown.isChecked()).putInt("gameVolume", gameVolume.getProgress()).putInt("voiceVolume", voiceVolume.getProgress())
                .putInt("size", size.getCheckedRadioButtonId()).putInt("speed", speed.getCheckedRadioButtonId())
                .putInt("service", service.getCheckedRadioButtonId()).putString("server", server.getText().toString().trim()).putBoolean("keep", keep.isChecked())
                .putString("text", label.getText().toString().trim()).apply();
    }

    /** The videos of this app; Android shows an app its own files without a permission. */
    private void showVideos() {
        listed = Recorder.last;
        list.removeAllViews();
        String[] columns = {MediaStore.Video.Media._ID, MediaStore.Video.Media.DISPLAY_NAME, MediaStore.Video.Media.DURATION, MediaStore.Video.Media.SIZE};
        try (Cursor c = getContentResolver().query(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, columns, MediaStore.Video.Media.RELATIVE_PATH + " LIKE ?",
                new String[] {"%NEX Studio%"}, MediaStore.Video.Media.DATE_ADDED + " DESC")) {
            while (c != null && c.moveToNext() && list.getChildCount() < 30) {
                Uri uri = ContentUris.withAppendedId(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, c.getLong(0));
                String name = c.getString(1);
                long s = c.getLong(2) / 1000;
                TextView row = text(name + "\n" + String.format(Locale.getDefault(), "%d:%02d   %.1f MB", s / 60, s % 60, c.getLong(3) / 1e6), 15, WHITE);
                row.setPadding(0, dp(12), 0, dp(12));
                row.setMinHeight(dp(56));
                row.setOnClickListener(v -> menu(uri, name));
                list.addView(row);
            }
        }
        if (list.getChildCount() == 0) list.addView(text(getString(R.string.none), 15, GREY));
    }

    private void menu(Uri uri, String name) {
        new AlertDialog.Builder(this).setTitle(name).setPositiveButton(R.string.play, (d, w) -> open(new Intent(Intent.ACTION_VIEW).setDataAndType(uri, "video/mp4")))
                .setNeutralButton(R.string.share, (d, w) -> open(Intent.createChooser(new Intent(Intent.ACTION_SEND).setType("video/mp4").putExtra(Intent.EXTRA_STREAM, uri)
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION), name)))
                .setNegativeButton(R.string.delete, (d, w) -> new AlertDialog.Builder(this).setMessage(getString(R.string.delete_ask, name))
                        .setPositiveButton(R.string.delete, (d2, w2) -> {
                            getContentResolver().delete(uri, null, null);
                            showVideos();
                        }).setNegativeButton(R.string.cancel, null).show()).show();
    }

    private void open(Intent intent) {
        try {
            startActivity(intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION));
        } catch (ActivityNotFoundException e) {
            Recorder.message = String.valueOf(e.getMessage());
        }
    }

    private TextView heading(int s) {
        TextView t = text(getString(s), 18, CYAN);
        t.setTypeface(Typeface.DEFAULT_BOLD);
        return t;
    }

    private EditText field(int hint, int most, String value) {
        EditText e = new EditText(this);
        e.setHint(hint);
        e.setSingleLine(true);
        e.setTextColor(WHITE);
        e.setHintTextColor(GREY);
        e.setFilters(new InputFilter[] {new InputFilter.LengthFilter(most)});
        e.setText(value);
        return e;
    }

    private CheckBox box(LinearLayout to, int s, String key, boolean standard) {
        CheckBox b = new CheckBox(this);
        b.setText(s);
        b.setTextSize(17);
        b.setTextColor(WHITE);
        b.setMinHeight(dp(52));
        b.setChecked(saved.getBoolean(key, standard));
        to.addView(b, spaced(0));
        return b;
    }

    /** 0 to 200 per cent. */
    private SeekBar volume(LinearLayout to, String key) {
        SeekBar b = new SeekBar(this);
        b.setMax(200);
        b.setProgress(saved.getInt(key, 100));
        b.setMinimumHeight(dp(40));
        to.addView(b, spaced(0));
        return b;
    }

    private RadioGroup choice(LinearLayout to, String key, int[] values, String unit, int standard) {
        RadioGroup g = new RadioGroup(this);
        g.setOrientation(LinearLayout.HORIZONTAL);
        for (int v : values) {
            RadioButton b = new RadioButton(this);
            b.setId(v);
            b.setText(v + unit);
            b.setTextSize(17);
            b.setTextColor(WHITE);
            b.setMinHeight(dp(52));
            g.addView(b, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1));
        }
        g.check(saved.getInt(key, standard));
        to.addView(g, spaced(0));
        return g;
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private TextView text(String s, int size, int color) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(size);
        t.setTextColor(color);
        return t;
    }

    private Button button(int color, int front, int size, int height) {
        Button b = new Button(this);
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(color);
        shape.setCornerRadius(dp(14));
        b.setBackground(shape);
        b.setTextColor(front);
        b.setTextSize(size);
        b.setAllCaps(false);
        b.setGravity(Gravity.CENTER);
        b.setMinHeight(dp(height));
        return b;
    }

    private LinearLayout.LayoutParams spaced(int top) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        p.topMargin = dp(top);
        return p;
    }
}
