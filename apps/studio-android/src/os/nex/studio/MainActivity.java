package os.nex.studio;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.media.projection.MediaProjectionManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.util.ArrayList;
import java.util.List;

/** The only screen: a big button, the choice of the microphone and the state. */
public class MainActivity extends Activity {
    private static final int ASK_SCREEN = 1, ASK_PERMISSIONS = 2;
    private static final int BACK = 0xFF050816, CARD = 0xFF111827, CYAN = 0xFF00E5FF, RED = 0xFFEF4444, WHITE = 0xFFF8FAFC, GREY = 0xFF94A3B8;

    private final Handler clock = new Handler(Looper.getMainLooper());
    private CheckBox microphone;
    private Button record;
    private TextView state;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        int gap = dp(20);
        LinearLayout column = new LinearLayout(this);
        column.setOrientation(LinearLayout.VERTICAL);
        column.setPadding(gap, gap * 2, gap, gap);

        TextView title = text("NEX Studio", 30, WHITE);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        column.addView(title);
        column.addView(text(getString(R.string.intro), 16, GREY), spaced(8));

        microphone = new CheckBox(this);
        microphone.setText(R.string.microphone);
        microphone.setTextSize(17);
        microphone.setTextColor(WHITE);
        microphone.setMinHeight(dp(56));
        column.addView(microphone, spaced(20));

        record = button(CYAN, BACK, 22, 72);
        record.setOnClickListener(v -> toggle());
        column.addView(record, spaced(12));
        state = text("", 16, WHITE);
        state.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_NONE);
        column.addView(state, spaced(20));

        Button open = button(CARD, WHITE, 16, 52);
        open.setText(R.string.open);
        open.setOnClickListener(v -> openLast());
        column.addView(open, spaced(20));

        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(BACK);
        scroll.addView(column);
        setContentView(scroll);
    }

    @Override
    protected void onResume() {
        super.onResume();
        clock.post(tick);
    }

    @Override
    protected void onPause() {
        clock.removeCallbacks(tick);
        super.onPause();
    }

    private final Runnable tick = new Runnable() {
        @Override
        public void run() {
            boolean on = Recorder.running;
            record.setText(on ? R.string.stop : R.string.record);
            record.setTextColor(on ? WHITE : BACK);
            ((GradientDrawable) record.getBackground()).setColor(on ? RED : CYAN);
            microphone.setEnabled(!on);
            state.setText(on ? getString(R.string.recording, Recorder.time()) : Recorder.message != null ? Recorder.message : getString(R.string.ready));
            clock.postDelayed(this, 300);
        }
    };

    private void toggle() {
        if (Recorder.running) {
            startService(new Intent(this, Recorder.class).setAction(Recorder.STOP));
            return;
        }
        List<String> ask = new ArrayList<>();
        if (microphone.isChecked() && !allowed(Manifest.permission.RECORD_AUDIO)) ask.add(Manifest.permission.RECORD_AUDIO);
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
        startForegroundService(new Intent(this, Recorder.class).setAction(Recorder.START).putExtra("result", result).putExtra("data", data)
                .putExtra("microphone", microphone.isChecked()));
    }

    private void openLast() {
        if (Recorder.last == null) {
            if (!Recorder.running) Recorder.message = getString(R.string.none);
            return;
        }
        try {
            startActivity(new Intent(Intent.ACTION_VIEW).setDataAndType(Recorder.last, "video/mp4").addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION));
        } catch (android.content.ActivityNotFoundException e) {
            Recorder.message = getString(R.string.ready);
        }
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
