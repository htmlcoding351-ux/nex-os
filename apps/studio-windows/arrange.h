// The preview as a place to work: things are moved with the mouse, and made larger at their corner, with the wheel or with
// the keys. Included by nex-studio.cpp.
#pragma once

static int picked = NOTHING;
static int moving_how = 0;  // 1: moves, 2: changes the size
static Box moving_box;
static double moving_x, moving_y;

// The area of the video in the preview; the rest is black.
static RECT video_area(HWND preview) {
    RECT r;
    GetClientRect(preview, &r);
    std::lock_guard<std::mutex> l(engine.lock);
    double k = std::min(static_cast<double>(r.right) / engine.shown.cx, static_cast<double>(r.bottom) / engine.shown.cy);
    int w = static_cast<int>(engine.shown.cx * k), h = static_cast<int>(engine.shown.cy * k), x = (r.right - w) / 2, y = (r.bottom - h) / 2;
    return {x, y, x + w, y + h};
}

static std::vector<Box> boxes_now() {
    std::lock_guard<std::mutex> l(engine.lock);
    return engine.boxes;
}
static bool box_of(int thing, Box &found) {
    for (const Box &b : boxes_now()) if (b.thing == thing) return found = b, true;
    return false;
}

// Gives the thing a place, and keeps a part of it where it can be reached with the mouse.
static void place(const Box &from, double x, double y, double size) {
    double k = std::max(from.thing == WORDS ? 0.02 : 0.04, std::min(from.thing == WORDS ? 1. : 3., size)) / from.size;
    double w = from.w * k, h = from.h * k;
    x = std::max(0.03 - w, std::min(0.97, x));
    y = std::max(0.03 - h, std::min(0.97, y));
    change_scene([&](Scene &s) { if (Place *p = place_of(s, from.thing)) *p = {x, y, from.size * k}; });
}

static void nudge(int thing, double dx, double dy, double k) {  // k: how much larger, around the middle
    Box b;
    if (box_of(thing, b)) place(b, b.x + dx - b.w * (k - 1) / 2, b.y + dy - b.h * (k - 1) / 2, b.size * k);
}

static void take_away(int thing) {
    change_scene([&](Scene &s) {
        if (thing == WORDS) s.text.clear();
        else if (thing == PHOTO) s.picture.clear();
        else if (thing == FACE) s.camera = false;
        else if (thing >= WINDOWS && thing - WINDOWS < static_cast<int>(s.extras.size())) s.extras.erase(s.extras.begin() + (thing - WINDOWS));
    });
    picked = NOTHING;
    fill();
}

static void thing_menu(HWND preview, int x, int y) {
    if (picked == NOTHING) return;
    HMENU m = CreatePopupMenu();
    AppendMenu(m, MF_STRING, 1, tr(L"Larger\t+", L"Perbesar\t+"));
    AppendMenu(m, MF_STRING, 2, tr(L"Smaller\t-", L"Perkecil\t-"));
    if (picked < WINDOWS) AppendMenu(m, MF_STRING, 3, tr(L"Back to the usual place", L"Kembali ke tempat semula"));
    else {
        AppendMenu(m, MF_STRING, 4, tr(L"Fill the screen", L"Penuhi layar"));
        AppendMenu(m, MF_STRING, 5, tr(L"Bring to the front", L"Taruh paling depan"));
    }
    AppendMenu(m, MF_SEPARATOR, 0, nullptr);
    AppendMenu(m, MF_STRING, 6, tr(L"Remove\tDel", L"Hapus\tDel"));
    int what = TrackPopupMenu(m, TPM_RETURNCMD | TPM_RIGHTBUTTON, x, y, 0, preview, nullptr);
    DestroyMenu(m);
    Box b;
    if (what == 1) nudge(picked, 0, 0, 1.25);
    if (what == 2) nudge(picked, 0, 0, 0.8);
    if (what == 3) change_scene([](Scene &s) { *place_of(s, picked) = {}; });
    if (what == 4 && box_of(picked, b)) {
        double size = b.size * std::min(1 / b.w, 1 / b.h), k = size / b.size;
        place(b, (1 - b.w * k) / 2, (1 - b.h * k) / 2, size);
    }
    if (what == 5) change_scene([](Scene &s) {
        size_t i = picked - WINDOWS;
        if (i >= s.extras.size()) return;
        std::rotate(s.extras.begin() + static_cast<std::ptrdiff_t>(i), s.extras.begin() + static_cast<std::ptrdiff_t>(i) + 1, s.extras.end());
        picked = WINDOWS + static_cast<int>(s.extras.size()) - 1;
    });
    if (what == 6) take_away(picked);
}

static LRESULT CALLBACK handle_preview(HWND w, UINT m, WPARAM a, LPARAM b, UINT_PTR, DWORD_PTR) {
    RECT v = video_area(w);
    const double vw = std::max<double>(1, v.right - v.left), vh = std::max<double>(1, v.bottom - v.top);
    double x = (GET_X_LPARAM(b) - v.left) / vw, y = (GET_Y_LPARAM(b) - v.top) / vh;
    auto at_corner = [&](const Box &t) { return std::abs(x - t.x - t.w) * vw < px(9) && std::abs(y - t.y - t.h) * vh < px(9); };
    auto hit = [&] {
        auto all = boxes_now();
        for (size_t i = all.size(); i--;) if (x >= all[i].x && y >= all[i].y && x <= all[i].x + all[i].w && y <= all[i].y + all[i].h) return all[i].thing;
        return static_cast<int>(NOTHING);
    };
    Box t;
    switch (m) {
    case WM_NCHITTEST: return HTCLIENT;
    case WM_GETDLGCODE: return DLGC_WANTARROWS | DLGC_WANTCHARS;
    case WM_SETFOCUS: case WM_KILLFOCUS: InvalidateRect(w, nullptr, FALSE); return 0;
    case WM_LBUTTONDOWN: case WM_RBUTTONDOWN:
        SetFocus(w);
        moving_how = picked != NOTHING && box_of(picked, t) && at_corner(t) ? 2 : 1;
        if (moving_how == 1) picked = hit();
        if (picked == NOTHING || !box_of(picked, moving_box)) moving_how = 0;
        InvalidateRect(w, nullptr, FALSE);
        if (m == WM_RBUTTONDOWN) {
            POINT p{GET_X_LPARAM(b), GET_Y_LPARAM(b)};
            ClientToScreen(w, &p);
            moving_how = 0;
            thing_menu(w, p.x, p.y);
        } else if (moving_how) {
            moving_x = x, moving_y = y;
            engine.moving = true;
            SetCapture(w);
        }
        return 0;
    case WM_MOUSEMOVE:
        if (moving_how == 1) place(moving_box, moving_box.x + x - moving_x, moving_box.y + y - moving_y, moving_box.size);
        if (moving_how == 2) place(moving_box, moving_box.x, moving_box.y, moving_box.size * std::max((x - moving_box.x) / moving_box.w, (y - moving_box.y) / moving_box.h));
        SetCursor(LoadCursor(nullptr, moving_how == 2 || (picked != NOTHING && box_of(picked, t) && at_corner(t)) ? IDC_SIZENWSE : hit() != NOTHING ? IDC_SIZEALL : IDC_ARROW));
        return 0;
    case WM_SETCURSOR: return TRUE;
    case WM_LBUTTONUP: if (moving_how) ReleaseCapture(); return 0;
    case WM_CAPTURECHANGED:
        moving_how = 0;
        engine.moving = false;
        return 0;
    case WM_MOUSEWHEEL:
        if (picked != NOTHING) nudge(picked, 0, 0, GET_WHEEL_DELTA_WPARAM(a) > 0 ? 1.1 : 1 / 1.1);
        return 0;
    case WM_KEYDOWN: {
        const double step = GetKeyState(VK_SHIFT) < 0 ? 0.002 : 0.02;
        auto all = boxes_now();
        if (a == VK_SPACE && !all.empty()) {  // the next thing, for everybody without a mouse
            size_t i = 0;
            while (i < all.size() && all[i].thing != picked) i++;
            picked = all[i + 1 < all.size() ? i + 1 : 0].thing;
            InvalidateRect(w, nullptr, FALSE);
        }
        if (picked == NOTHING) return 0;
        if (a == VK_LEFT) nudge(picked, -step, 0, 1);
        if (a == VK_RIGHT) nudge(picked, step, 0, 1);
        if (a == VK_UP) nudge(picked, 0, -step, 1);
        if (a == VK_DOWN) nudge(picked, 0, step, 1);
        if (a == VK_OEM_PLUS || a == VK_ADD) nudge(picked, 0, 0, 1.1);
        if (a == VK_OEM_MINUS || a == VK_SUBTRACT) nudge(picked, 0, 0, 1 / 1.1);
        if (a == VK_DELETE) take_away(picked);
        return 0;
    }
    case WM_NCDESTROY: RemoveWindowSubclass(w, handle_preview, 1); break;
    }
    return DefSubclassProc(w, m, a, b);
}

// The frame around the chosen thing; only here, never in the video.
static void paint_picked(HDC dc, HWND preview) {
    Box t;
    RECT v = video_area(preview);
    if (GetFocus() == preview && picked == NOTHING) {
        RECT all;
        GetClientRect(preview, &all);
        HBRUSH b = CreateSolidBrush(CYAN);
        FrameRect(dc, &all, b);
        DeleteObject(b);
    }
    if (picked == NOTHING || !box_of(picked, t)) return;
    int vw = v.right - v.left, vh = v.bottom - v.top;
    RECT r{v.left + static_cast<LONG>(t.x * vw), v.top + static_cast<LONG>(t.y * vh), v.left + static_cast<LONG>((t.x + t.w) * vw), v.top + static_cast<LONG>((t.y + t.h) * vh)};
    RECT corner{r.right - px(5), r.bottom - px(5), r.right + px(5), r.bottom + px(5)};
    HBRUSH b = CreateSolidBrush(CYAN);
    FrameRect(dc, &r, b);
    FillRect(dc, &corner, b);
    DeleteObject(b);
}

static void add_extra(const wstring &name, HWND window) {
    if (IsIconic(window)) ShowWindow(window, SW_SHOWNOACTIVATE);  // Windows has no picture of a minimised window
    RECT f = window_frame(window);
    SIZE z;
    {
        std::lock_guard<std::mutex> l(engine.lock);
        z = engine.shown;
    }
    double shape = f.right > f.left ? static_cast<double>(f.bottom - f.top) / (f.right - f.left) * z.cx / z.cy : 1;  // its height for a width of 1
    change_scene([&](Scene &s) {
        if (s.extras.size() >= MOST_EXTRAS) return;
        double n = static_cast<double>(s.extras.size()), size = s.stage && s.extras.empty() ? std::min(1., 1 / shape) : std::min(0.45, 0.45 / shape);
        Place at{0.04 + 0.05 * n, 0.04 + 0.05 * n, size};
        if (s.stage && s.extras.empty()) at = {(1 - size) / 2, (1 - size * shape) / 2, size};
        s.extras.push_back({window, name, at});
        picked = WINDOWS + static_cast<int>(s.extras.size()) - 1;
    });
}

static void choose_extra() {
    Scene now = scene_now();
    if (now.extras.size() >= MOST_EXTRAS) {
        say(tr(L"Four windows are the most for one scene.", L"Paling banyak empat jendela dalam satu adegan."));
        return;
    }
    refresh();
    HMENU m = CreatePopupMenu();
    std::vector<size_t> shown;
    for (size_t i = 0; i < sources.size(); i++) {
        bool there = !sources[i].window || sources[i].window == now.window;
        for (auto &e : now.extras) there = there || e.window == sources[i].window;
        if (there) continue;
        wstring name = sources[i].name.substr(0, 80);
        for (size_t k = 0; (k = name.find(L'&', k)) != wstring::npos; k += 2) name.insert(k, 1, L'&');
        shown.push_back(i);
        AppendMenu(m, MF_STRING, shown.size(), name.c_str());
    }
    if (shown.empty()) AppendMenu(m, MF_GRAYED, 999, tr(L"No other window is open", L"Tidak ada jendela lain yang terbuka"));
    RECT r;
    GetWindowRect(item(EXTRA), &r);
    int what = TrackPopupMenu(m, TPM_RETURNCMD, r.left, r.bottom, 0, main_window, nullptr);
    DestroyMenu(m);
    if (what < 1 || what > static_cast<int>(shown.size())) return;
    add_extra(sources[shown[what - 1]].name, sources[shown[what - 1]].window);
    if (!engine.recording) say(tr(L"Drag it in the preview, and its corner to change the size. Do not minimise or fully cover the window itself.",
                                  L"Geser di pratinjau, dan tarik sudutnya untuk ubah ukuran. Jendela aslinya jangan diminimize atau tertutup penuh."));
}
