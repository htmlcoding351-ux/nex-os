// A window that shows the finished picture and nothing else: for a projector or a second screen, or to share in a meeting.
// It has a thread of its own, so that the buttons of the program stay quick. Included by nex-studio.cpp.
#pragma once

class Viewer {
    std::thread thread;
    std::atomic<HWND> window{nullptr};
    std::atomic<bool> begun{false};
    std::mutex lock;
    std::vector<BYTE> pixels;
    int w = 0, h = 0;
    WINDOWPLACEMENT before{};
    bool full = false;

    void fill_screen(HWND v, bool on) {
        if (on == full) return;
        full = on;
        const LONG_PTR frame = WS_OVERLAPPEDWINDOW;
        LONG_PTR style = GetWindowLongPtr(v, GWL_STYLE);
        if (on) {
            MONITORINFO m{};
            m.cbSize = sizeof m;
            before.length = sizeof before;
            GetWindowPlacement(v, &before);
            GetMonitorInfo(MonitorFromWindow(v, MONITOR_DEFAULTTONEAREST), &m);
            SetWindowLongPtr(v, GWL_STYLE, style & ~frame);
            SetWindowPos(v, HWND_TOP, m.rcMonitor.left, m.rcMonitor.top, m.rcMonitor.right - m.rcMonitor.left, m.rcMonitor.bottom - m.rcMonitor.top, SWP_FRAMECHANGED | SWP_NOOWNERZORDER);
        } else {
            SetWindowLongPtr(v, GWL_STYLE, style | frame);
            SetWindowPlacement(v, &before);
            SetWindowPos(v, nullptr, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED);
        }
    }

    void paint(HWND v) {
        PAINTSTRUCT p;
        HDC dc = BeginPaint(v, &p);
        RECT r;
        GetClientRect(v, &r);
        std::lock_guard<std::mutex> l(lock);
        if (!w) {
            FillRect(dc, &r, static_cast<HBRUSH>(GetStockObject(BLACK_BRUSH)));
        } else {
            double k = std::min(static_cast<double>(r.right) / w, static_cast<double>(r.bottom) / h);
            int tw = static_cast<int>(w * k), th = static_cast<int>(h * k), x = (r.right - tw) / 2, y = (r.bottom - th) / 2;
            BITMAPINFO b{};
            b.bmiHeader = {sizeof(BITMAPINFOHEADER), w, -h, 1, 32, BI_RGB, 0, 0, 0, 0, 0};
            SetStretchBltMode(dc, tw == w ? COLORONCOLOR : HALFTONE);
            SetBrushOrgEx(dc, 0, 0, nullptr);
            StretchDIBits(dc, x, y, tw, th, 0, 0, w, h, pixels.data(), &b, DIB_RGB_COLORS, SRCCOPY);
            for (RECT e : {RECT{0, 0, r.right, y}, RECT{0, y + th, r.right, r.bottom}, RECT{0, y, x, y + th}, RECT{x + tw, y, r.right, y + th}})
                FillRect(dc, &e, static_cast<HBRUSH>(GetStockObject(BLACK_BRUSH)));
        }
        EndPaint(v, &p);
    }

    static LRESULT CALLBACK handle(HWND v, UINT m, WPARAM a, LPARAM b) {
        auto *me = reinterpret_cast<Viewer *>(GetWindowLongPtr(v, GWLP_USERDATA));
        switch (m) {
        case WM_PAINT: if (me) return me->paint(v), 0; break;
        case WM_ERASEBKGND: return 1;
        case WM_LBUTTONDBLCLK: if (me) me->fill_screen(v, !me->full); return 0;
        case WM_KEYDOWN:
            if (!me) return 0;
            if (a == VK_F11) me->fill_screen(v, !me->full);
            if (a == VK_ESCAPE) me->fill_screen(v, false);
            return 0;
        case WM_SETCURSOR:
            if (me && me->full && LOWORD(b) == HTCLIENT) return SetCursor(nullptr), TRUE;
            break;
        case WM_DESTROY: PostQuitMessage(0); return 0;
        }
        return DefWindowProc(v, m, a, b);
    }

    static BOOL CALLBACK other_screen(HMONITOR m, HDC, LPRECT r, LPARAM found) {
        if (m == MonitorFromWindow(main_of(), MONITOR_DEFAULTTOPRIMARY)) return TRUE;
        *reinterpret_cast<RECT *>(found) = *r;
        return FALSE;
    }
    static HWND &main_of() {
        static HWND w = nullptr;
        return w;
    }

public:
    HWND handle_of() const { return window; }
    bool open() const { return window; }

    void show(HWND main) {
        if (window) {
            SetForegroundWindow(window);
            return;
        }
        end();
        main_of() = main;
        begun = false;
        thread = std::thread([this] {
            WNDCLASSEX c{};
            c.cbSize = sizeof c;
            c.style = CS_DBLCLKS | CS_HREDRAW | CS_VREDRAW;
            c.lpfnWndProc = handle;
            c.hInstance = GetModuleHandle(nullptr);
            c.hIcon = LoadIcon(c.hInstance, MAKEINTRESOURCE(1));
            c.hCursor = LoadCursor(nullptr, IDC_ARROW);
            c.lpszClassName = L"NexStudioViewer";
            RegisterClassEx(&c);
            RECT other{};
            EnumDisplayMonitors(nullptr, nullptr, other_screen, reinterpret_cast<LPARAM>(&other));
            bool second = other.right > other.left;
            full = false;
            HWND v = CreateWindowEx(0, c.lpszClassName, tr(L"Viewer screen - NEX Studio", L"Layar penonton - NEX Studio"), WS_OVERLAPPEDWINDOW, second ? other.left + 40 : CW_USEDEFAULT,
                                    second ? other.top + 40 : CW_USEDEFAULT, 800, 489, nullptr, nullptr, c.hInstance, nullptr);
            window = v;
            begun = true;
            if (!v) return;
            SetWindowLongPtr(v, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(this));
            ShowWindow(v, SW_SHOW);
            if (second) fill_screen(v, true);
            MSG m;
            while (GetMessage(&m, nullptr, 0, 0) > 0) TranslateMessage(&m), DispatchMessage(&m);
            window = nullptr;
        });
        while (!begun) Sleep(5);  // or a second click would find a thread without a window
    }
    void end() {
        if (HWND v = window) PostMessage(v, WM_CLOSE, 0, 0);
        if (thread.joinable()) thread.join();
    }

    void give(const BYTE *from, int fw, int fh) {
        HWND v = window;
        if (!v) return;
        {
            std::lock_guard<std::mutex> l(lock);
            pixels.assign(from, from + static_cast<size_t>(fw) * fh * 4);
            w = fw, h = fh;
        }
        InvalidateRect(v, nullptr, FALSE);
    }
};
