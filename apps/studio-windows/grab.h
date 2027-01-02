// The picture of one window that lies on the virtual screen. Every window has a thread, because Windows needs up to 40 ms
// to hand out the picture of one, and several of them must not slow the video down. Included by nex-studio.cpp.
#pragma once

class Grab {
    std::thread thread;
    std::atomic<bool> stop{false};
    std::atomic<int> want_w{0}, want_h{0};
    std::mutex lock;
    std::vector<BYTE> pixels;  // already in the size it has in the video
    int w = 0, h = 0;

    void run() {
        Nap nap;
        std::unique_ptr<Scaler> scaler;
        std::vector<BYTE> from, to;
        HDC screen = GetDC(nullptr), dc = CreateCompatibleDC(screen);
        HBITMAP bitmap = nullptr;
        HGDIOBJ old = nullptr;
        BYTE *bits = nullptr;
        int bw = 0, bh = 0;
        while (!stop) {
            ULONGLONG start = GetTickCount64();
            int tw = want_w, th = want_h;
            RECT outer{}, frame = window_frame(window);
            GetWindowRect(window, &outer);
            int ow = outer.right - outer.left, oh = outer.bottom - outer.top;
            int fw = std::min<int>(frame.right - frame.left, ow) & ~1, fh = std::min<int>(frame.bottom - frame.top, oh);
            int fx = std::max<int>(0, std::min<int>(frame.left - outer.left, ow - fw)), fy = std::max<int>(0, std::min<int>(frame.top - outer.top, oh - fh));
            // A minimised window or one that hangs keeps its last picture.
            if (tw > 0 && th > 0 && fw >= 2 && fh >= 2 && ow <= 8192 && oh <= 8192 && IsWindow(window) && !IsIconic(window) && !IsHungAppWindow(window)) {
                if (bw != ow || bh != oh) {
                    if (bitmap) SelectObject(dc, old), DeleteObject(bitmap);
                    BITMAPINFO b{};
                    b.bmiHeader = {sizeof(BITMAPINFOHEADER), ow, -oh, 1, 32, BI_RGB, 0, 0, 0, 0, 0};
                    bitmap = CreateDIBSection(dc, &b, DIB_RGB_COLORS, reinterpret_cast<void **>(&bits), nullptr, 0);
                    bw = bitmap ? ow : 0, bh = oh;
                    if (bitmap) old = SelectObject(dc, bitmap);
                }
                if (bitmap && PrintWindow(window, dc, PW_RENDERFULLCONTENT)) {
                    GdiFlush();
                    from.resize(static_cast<size_t>(fw) * fh * 4);
                    for (int y = 0; y < fh; y++) memcpy(&from[static_cast<size_t>(y) * fw * 4], bits + (static_cast<size_t>(y + fy) * ow + fx) * 4, static_cast<size_t>(fw) * 4);
                    if (tw == fw && th == fh) {
                        to.swap(from);
                    } else {
                        if (!scaler || scaler->fw != fw || scaler->fh != fh || scaler->tw != tw || scaler->th != th) scaler = std::make_unique<Scaler>(fw, fh, tw, th);
                        to.resize(static_cast<size_t>(tw) * th * 4);
                        scaler->run(from.data(), to.data(), static_cast<size_t>(tw) * 4);
                    }
                    std::lock_guard<std::mutex> l(lock);
                    pixels.swap(to);
                    w = tw, h = th;
                }
            }
            LONGLONG rest = 33 - static_cast<LONGLONG>(GetTickCount64() - start);
            nap.wait(std::max(5LL, rest) * 10000);
        }
        if (bitmap) SelectObject(dc, old), DeleteObject(bitmap);
        DeleteDC(dc);
        ReleaseDC(nullptr, screen);
    }

public:
    const HWND window;
    explicit Grab(HWND window) : window(window) { thread = std::thread([this] { run(); }); }
    ~Grab() {
        stop = true;
        thread.join();
    }

    // Waits a moment for the first picture, so that nobody sees an empty card when the scene is switched.
    void first(int tw, int th) {
        want_w = tw, want_h = th;
        if (IsIconic(window) || IsHungAppWindow(window)) return;
        for (int i = 0; i < 50; i++) {
            {
                std::lock_guard<std::mutex> l(lock);
                if (w) return;
            }
            Sleep(5);
        }
    }

    // Draws it into the given place. While there is no picture yet, or the window is minimised from the start, a dark card.
    void draw(HDC dc, const RECT &r) {
        int tw = r.right - r.left, th = r.bottom - r.top;
        want_w = tw, want_h = th;
        std::lock_guard<std::mutex> l(lock);
        if (!w) {
            HBRUSH b = CreateSolidBrush(RGB(30, 41, 59));
            FillRect(dc, &r, b);
            DeleteObject(b);
            return;
        }
        BITMAPINFO b{};
        b.bmiHeader = {sizeof(BITMAPINFOHEADER), w, -h, 1, 32, BI_RGB, 0, 0, 0, 0, 0};
        SetStretchBltMode(dc, COLORONCOLOR);  // only for the moment until the picture has the new size
        StretchDIBits(dc, r.left, r.top, tw, th, 0, 0, w, h, pixels.data(), &b, DIB_RGB_COLORS, SRCCOPY);
        SetStretchBltMode(dc, HALFTONE);
    }
};
