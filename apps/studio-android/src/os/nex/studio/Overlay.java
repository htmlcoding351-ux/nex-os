package os.nex.studio;

import android.annotation.SuppressLint;
import android.content.Context;
import android.graphics.Color;
import android.graphics.Matrix;
import android.graphics.Outline;
import android.graphics.PixelFormat;
import android.graphics.SurfaceTexture;
import android.graphics.Typeface;
import android.hardware.camera2.CameraAccessException;
import android.hardware.camera2.CameraCaptureSession;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraDevice;
import android.hardware.camera2.CameraManager;
import android.hardware.camera2.CaptureRequest;
import android.hardware.camera2.params.OutputConfiguration;
import android.hardware.camera2.params.SessionConfiguration;
import android.util.Size;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.Surface;
import android.view.TextureView;
import android.view.View;
import android.view.ViewOutlineProvider;
import android.view.WindowManager;
import android.widget.TextView;
import java.util.Collections;

/** The face of the user and a text on top of all apps. They are on the screen, so they are in the video. Both can be dragged. */
class Overlay {
    private final Context context;
    private final WindowManager windows;
    private View face, label;
    private CameraDevice device;
    private boolean closed;
    boolean cameraFailed;

    Overlay(Context c) {
        context = c;
        windows = c.getSystemService(WindowManager.class);
    }

    private int dp(int v) {
        return Math.round(v * context.getResources().getDisplayMetrics().density);
    }

    @SuppressLint("ClickableViewAccessibility")  // dragging is an extra, nothing depends on it
    private void show(View v, int w, int h, int x, int y) {
        WindowManager.LayoutParams p = new WindowManager.LayoutParams(w, h, WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_HARDWARE_ACCELERATED, PixelFormat.TRANSLUCENT);
        p.gravity = Gravity.TOP | Gravity.START;
        p.x = x;
        p.y = y;
        float[] from = new float[4];
        v.setOnTouchListener((view, e) -> {
            if (e.getAction() == MotionEvent.ACTION_DOWN) {
                from[0] = e.getRawX();
                from[1] = e.getRawY();
                from[2] = p.x;
                from[3] = p.y;
            } else if (e.getAction() == MotionEvent.ACTION_MOVE) {
                p.x = (int) (from[2] + e.getRawX() - from[0]);
                p.y = (int) (from[3] + e.getRawY() - from[1]);
                windows.updateViewLayout(view, p);
            }
            return true;
        });
        windows.addView(v, p);
    }

    void text(String s) {
        TextView t = new TextView(context);
        t.setText(s);
        t.setTextSize(22);
        t.setTextColor(Color.WHITE);
        t.setTypeface(Typeface.DEFAULT_BOLD);
        t.setShadowLayer(dp(3), 0, dp(1), Color.BLACK);
        t.setPadding(dp(10), dp(6), dp(10), dp(6));
        label = t;
        show(t, WindowManager.LayoutParams.WRAP_CONTENT, WindowManager.LayoutParams.WRAP_CONTENT, dp(12), dp(70));
    }

    void camera() {
        int side = dp(120);
        TextureView t = new TextureView(context);
        t.setOutlineProvider(new ViewOutlineProvider() {
            @Override
            public void getOutline(View v, Outline o) {
                o.setOval(0, 0, v.getWidth(), v.getHeight());
            }
        });
        t.setClipToOutline(true);
        t.setSurfaceTextureListener(new TextureView.SurfaceTextureListener() {
            @Override
            public void onSurfaceTextureAvailable(SurfaceTexture s, int w, int h) {
                open(t, s);
            }

            @Override
            public void onSurfaceTextureSizeChanged(SurfaceTexture s, int w, int h) {
            }

            @Override
            public boolean onSurfaceTextureDestroyed(SurfaceTexture s) {
                return true;
            }

            @Override
            public void onSurfaceTextureUpdated(SurfaceTexture s) {
            }
        });
        face = t;
        show(t, side, side, dp(16), dp(130));
    }

    @SuppressLint("MissingPermission")  // the service has checked it
    private void open(TextureView view, SurfaceTexture texture) {
        try {
            CameraManager m = context.getSystemService(CameraManager.class);
            String id = null;
            for (String i : m.getCameraIdList()) {
                Integer side = m.getCameraCharacteristics(i).get(CameraCharacteristics.LENS_FACING);
                if (id == null || (side != null && side == CameraCharacteristics.LENS_FACING_FRONT)) id = i;
            }
            if (id == null) {
                cameraFailed = true;
                return;
            }
            Size best = new Size(640, 480);  // every camera has this size
            texture.setDefaultBufferSize(best.getWidth(), best.getHeight());
            // The picture lies on its side in the square window; cut it instead of squeezing it.
            Matrix x = new Matrix();
            float c = view.getWidth() / 2f;
            x.setScale(1, (float) best.getWidth() / best.getHeight(), c, c);
            view.setTransform(x);
            Surface surface = new Surface(texture);
            m.openCamera(id, context.getMainExecutor(), new CameraDevice.StateCallback() {
                @Override
                public void onOpened(CameraDevice d) {
                    if (closed) {
                        d.close();
                        return;
                    }
                    device = d;
                    preview(d, surface);
                }

                @Override
                public void onDisconnected(CameraDevice d) {
                    d.close();
                }

                @Override
                public void onError(CameraDevice d, int error) {
                    cameraFailed = true;
                    d.close();
                }
            });
        } catch (CameraAccessException | RuntimeException e) {
            android.util.Log.w("NexStudio", "camera", e);
            cameraFailed = true;
        }
    }

    private void preview(CameraDevice d, Surface surface) {
        try {
            CaptureRequest.Builder r = d.createCaptureRequest(CameraDevice.TEMPLATE_RECORD);
            r.addTarget(surface);
            d.createCaptureSession(new SessionConfiguration(SessionConfiguration.SESSION_REGULAR, Collections.singletonList(new OutputConfiguration(surface)),
                    context.getMainExecutor(), new CameraCaptureSession.StateCallback() {
                @Override
                public void onConfigured(CameraCaptureSession s) {
                    try {
                        if (!closed) s.setRepeatingRequest(r.build(), null, null);
                    } catch (CameraAccessException | IllegalStateException e) {
                        cameraFailed = true;
                    }
                }

                @Override
                public void onConfigureFailed(CameraCaptureSession s) {
                    cameraFailed = true;
                }
            }));
        } catch (CameraAccessException | IllegalStateException e) {
            cameraFailed = true;
        }
    }

    void close() {
        closed = true;
        if (device != null) device.close();
        for (View v : new View[] {face, label}) if (v != null) windows.removeView(v);
        face = label = null;
    }
}
