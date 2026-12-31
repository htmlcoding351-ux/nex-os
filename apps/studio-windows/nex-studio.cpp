// NEX Studio for Windows: records the screen or a window with text, a picture and sound to an MP4 file.
// Uses only what Windows 10 and 11 bring along (GDI, WASAPI, Media Foundation), so it is one file without an installer.
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#define NOMINMAX
#define _WIN32_WINNT 0x0A00
#include <windows.h>
#include <commctrl.h>
#include <commdlg.h>
#include <dwmapi.h>
#include <gdiplus.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <mmdeviceapi.h>
#include <audioclient.h>  // after the headers of Media Foundation, or MinGW reports double definitions
#include <shellapi.h>
#include <shlobj.h>
#include <uxtheme.h>
#include <algorithm>
#include <atomic>
#include <cstdio>
#include <deque>
#include <memory>
#include <string>
#include <thread>
#include <vector>

using std::wstring;

#ifndef PW_RENDERFULLCONTENT
#define PW_RENDERFULLCONTENT 2
#endif
#ifndef AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM
#define AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM 0x80000000
#endif
#ifndef AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY
#define AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY 0x08000000
#endif

static const int FPS = 30, RATE = 48000;
static const LONGLONG SECOND = 10000000;  // Media Foundation counts in 100 ns

static bool indonesian() {
    static const bool id = PRIMARYLANGID(GetUserDefaultUILanguage()) == LANG_INDONESIAN;
    return id;
}
static const wchar_t *tr(const wchar_t *en, const wchar_t *id) { return indonesian() ? id : en; }

template <class T> struct Com {
    T *p = nullptr;
    Com() = default;
    Com(const Com &) = delete;
    Com &operator=(const Com &) = delete;
    ~Com() { if (p) p->Release(); }
    T *operator->() const { return p; }
    T **operator&() { return &p; }
    explicit operator bool() const { return p; }
};

struct Failure { const wchar_t *what; HRESULT code; };
static void need(HRESULT hr, const wchar_t *what) { if (FAILED(hr)) throw Failure{what, hr}; }

struct Settings {
    HWND window = nullptr;  // null: the area of a screen
    RECT area{};
    wstring text, picture, file;
    bool computer = true, microphone = false;
};

// ---- Sound: one input, always delivered as 48 kHz stereo ------------------------------------------------------------

struct Input {
    Com<IAudioClient> client;
    Com<IAudioCaptureClient> capture;
    std::deque<short> waiting;
    bool flowing = false;

    bool open(bool loopback) {
        Com<IMMDeviceEnumerator> all;
        Com<IMMDevice> device;
        if (FAILED(CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_ALL, IID_PPV_ARGS(&all)))) return false;
        if (FAILED(all->GetDefaultAudioEndpoint(loopback ? eRender : eCapture, eConsole, &device))) return false;
        if (FAILED(device->Activate(__uuidof(IAudioClient), CLSCTX_ALL, nullptr, reinterpret_cast<void **>(&client)))) return false;
        WAVEFORMATEX f{WAVE_FORMAT_PCM, 2, RATE, RATE * 4, 4, 16, 0};
        DWORD flags = AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM | AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY | (loopback ? AUDCLNT_STREAMFLAGS_LOOPBACK : 0);
        return SUCCEEDED(client->Initialize(AUDCLNT_SHAREMODE_SHARED, flags, SECOND, 0, &f, nullptr)) &&
               SUCCEEDED(client->GetService(IID_PPV_ARGS(&capture))) && SUCCEEDED(client->Start());
    }

    void read() {
        UINT32 packet = 0;
        while (SUCCEEDED(capture->GetNextPacketSize(&packet)) && packet) {
            BYTE *data;
            UINT32 frames;
            DWORD flags;
            if (capture->GetBuffer(&data, &frames, &flags, nullptr, nullptr) != S_OK) break;
            auto *s = reinterpret_cast<const short *>(data);
            if (flags & AUDCLNT_BUFFERFLAGS_SILENT) waiting.insert(waiting.end(), frames * 2, 0);
            else waiting.insert(waiting.end(), s, s + frames * 2);
            capture->ReleaseBuffer(frames);
        }
        const size_t most = RATE * 2 / 2;  // half a second: the clocks of the sound card and the computer differ a little
        if (waiting.size() > most) waiting.erase(waiting.begin(), waiting.end() - RATE * 2 / 10);
    }

    // Windows sends nothing while the computer is silent, so sound starts to flow once a tenth of a second is there.
    void mix(std::vector<int> &out) {
        if (!flowing && waiting.size() < RATE * 2 / 10) return;
        flowing = waiting.size() >= out.size();
        size_t n = std::min(out.size(), waiting.size());
        for (size_t i = 0; i < n; i++) out[i] += waiting[i];
        waiting.erase(waiting.begin(), waiting.begin() + n);
    }
};

// ---- Picture ----------------------------------------------------------------------------------------------------------

static RECT window_frame(HWND w) {
    RECT r{};
    if (FAILED(DwmGetWindowAttribute(w, DWMWA_EXTENDED_FRAME_BOUNDS, &r, sizeof r)) || r.right <= r.left) GetWindowRect(w, &r);
    return r;
}

struct Canvas {
    int w, h;
    HDC screen = GetDC(nullptr), dc = CreateCompatibleDC(screen);
    HBITMAP bitmap = nullptr;
    HGDIOBJ old = nullptr;
    BYTE *pixels = nullptr;
    std::unique_ptr<Gdiplus::Bitmap> extra;  // text and picture, drawn once

    Canvas(int w, int h) : w(w), h(h) {
        BITMAPINFO b{};
        b.bmiHeader = {sizeof(BITMAPINFOHEADER), w, -h, 1, 32, BI_RGB, 0, 0, 0, 0, 0};
        bitmap = CreateDIBSection(dc, &b, DIB_RGB_COLORS, reinterpret_cast<void **>(&pixels), nullptr, 0);
        if (!bitmap) throw Failure{tr(L"Not enough memory for the picture", L"Memori tidak cukup untuk gambar"), E_OUTOFMEMORY};
        old = SelectObject(dc, bitmap);
    }
    ~Canvas() {
        SelectObject(dc, old);
        DeleteObject(bitmap);
        DeleteDC(dc);
        ReleaseDC(nullptr, screen);
    }

    void prepare(const Settings &s) {
        using namespace Gdiplus;
        if (s.text.empty() && s.picture.empty()) return;
        extra = std::make_unique<Bitmap>(w, h, PixelFormat32bppPARGB);
        Graphics g(extra.get());
        g.SetSmoothingMode(SmoothingModeAntiAlias);
        g.SetInterpolationMode(InterpolationModeHighQualityBicubic);
        if (!s.picture.empty()) {  // top right, at most a quarter of the video
            Image image(s.picture.c_str());
            if (image.GetLastStatus() != Ok || !image.GetWidth())
                throw Failure{tr(L"The picture cannot be opened", L"Gambar tidak bisa dibuka"), E_FAIL};
            REAL k = std::min({1.f, w / 4.f / image.GetWidth(), h / 4.f / image.GetHeight()}), iw = image.GetWidth() * k, ih = image.GetHeight() * k;
            g.DrawImage(&image, RectF(w - iw - h / 40.f, h / 40.f, iw, ih));
        }
        if (!s.text.empty()) {  // bottom left, white with a dark edge
            FontFamily font(L"Segoe UI");
            REAL size = std::max(16.f, h / 18.f);
            GraphicsPath path;
            path.AddString(s.text.c_str(), -1, font.IsAvailable() ? &font : FontFamily::GenericSansSerif(), FontStyleBold, size,
                           PointF(h / 40.f, h - size * 1.9f), nullptr);
            Pen edge(Color(255, 5, 8, 22), size / 7);
            edge.SetLineJoin(LineJoinRound);
            SolidBrush white(Color(255, 255, 255, 255));
            g.DrawPath(&edge, &path);
            g.FillPath(&white, &path);
        }
    }

    void draw(const Settings &s) {
        POINT origin{s.area.left, s.area.top};
        if (!s.window) {
            BitBlt(dc, 0, 0, w, h, screen, origin.x, origin.y, SRCCOPY | CAPTUREBLT);
        } else {
            if (IsIconic(s.window)) return;  // a minimised window keeps its last picture
            RECT outer, frame = window_frame(s.window);
            GetWindowRect(s.window, &outer);
            origin = {frame.left, frame.top};
            int ow = outer.right - outer.left, oh = outer.bottom - outer.top;
            HDC part = CreateCompatibleDC(screen);
            HBITMAP all = CreateCompatibleBitmap(screen, std::max(1, ow), std::max(1, oh));
            HGDIOBJ before = SelectObject(part, all);
            BOOL ok = PrintWindow(s.window, part, PW_RENDERFULLCONTENT);
            RECT whole{0, 0, w, h};
            FillRect(dc, &whole, static_cast<HBRUSH>(GetStockObject(BLACK_BRUSH)));
            if (ok) BitBlt(dc, 0, 0, std::min<int>(w, frame.right - frame.left), std::min<int>(h, frame.bottom - frame.top), part,
                           frame.left - outer.left, frame.top - outer.top, SRCCOPY);
            SelectObject(part, before);
            DeleteObject(all);
            DeleteDC(part);
        }
        CURSORINFO c{};
        c.cbSize = sizeof c;
        if (GetCursorInfo(&c) && (c.flags & CURSOR_SHOWING) && (!s.window || GetForegroundWindow() == s.window)) {
            ICONINFO i{};
            if (GetIconInfo(c.hCursor, &i)) {
                DrawIconEx(dc, c.ptScreenPos.x - origin.x - i.xHotspot, c.ptScreenPos.y - origin.y - i.yHotspot, c.hCursor, 0, 0, 0, nullptr, DI_NORMAL);
                if (i.hbmMask) DeleteObject(i.hbmMask);
                if (i.hbmColor) DeleteObject(i.hbmColor);
            }
        }
        if (extra) Gdiplus::Graphics(dc).DrawImage(extra.get(), 0, 0, w, h);
        GdiFlush();
    }
};

// ---- Recording --------------------------------------------------------------------------------------------------------

struct Recorder {
    Settings s;
    std::thread thread;
    std::atomic<bool> stop{false}, running{false};
    std::atomic<LONGLONG> length{0};
    wstring error, note;  // read them after the thread has ended
    HWND tell = nullptr;

    void start(const Settings &settings, HWND window) {
        s = settings;
        tell = window;
        stop = false;
        running = true;
        length = 0;
        error.clear();
        note.clear();
        thread = std::thread([this] {
            CoInitializeEx(nullptr, COINIT_MULTITHREADED);
            bool media = SUCCEEDED(MFStartup(MF_VERSION));
            try {
                if (!media) throw Failure{tr(L"Windows has no video support here (install the Media Feature Pack)",
                                             L"Windows ini tidak punya fitur video (pasang Media Feature Pack)"), E_FAIL};
                record();
            } catch (const Failure &f) {
                wchar_t code[32];
                swprintf(code, 32, L" (0x%08lX)", static_cast<unsigned long>(f.code));
                error = f.what + wstring(code);
            }
            if (media) MFShutdown();
            CoUninitialize();
            running = false;
            if (tell) PostMessage(tell, WM_APP, 0, 0);
        });
    }

    static void write(IMFSinkWriter *out, DWORD stream, const void *data, DWORD size, LONGLONG at, LONGLONG lasts) {
        Com<IMFMediaBuffer> buffer;
        Com<IMFSample> sample;
        BYTE *to;
        const wchar_t *full = tr(L"The video cannot be saved. Is the disk full?", L"Video tidak bisa disimpan. Apakah disk penuh?");
        need(MFCreateMemoryBuffer(size, &buffer), full);
        need(buffer->Lock(&to, nullptr, nullptr), full);
        memcpy(to, data, size);
        buffer->Unlock();
        buffer->SetCurrentLength(size);
        need(MFCreateSample(&sample), full);
        sample->AddBuffer(buffer.p);
        sample->SetSampleTime(at);
        sample->SetSampleDuration(lasts);
        need(out->WriteSample(stream, sample.p), full);
    }

    void record() {
        if (s.window) s.area = window_frame(s.window);
        int w = (s.area.right - s.area.left) & ~1, h = (s.area.bottom - s.area.top) & ~1;
        if (w < 64 || h < 64) throw Failure{tr(L"The window is too small or closed", L"Jendelanya terlalu kecil atau sudah ditutup"), E_INVALIDARG};
        if (w > 4096 || h > 2304) throw Failure{tr(L"This screen is larger than 4096 x 2304", L"Layar ini lebih besar dari 4096 x 2304"), E_INVALIDARG};
        Canvas canvas(w, h);
        canvas.prepare(s);

        Input computer, microphone;
        std::vector<Input *> inputs;
        if (s.computer) {
            if (computer.open(true)) inputs.push_back(&computer);
            else note = tr(L"No computer sound was found.", L"Suara komputer tidak ditemukan.");
        }
        if (s.microphone) {
            if (microphone.open(false)) inputs.push_back(&microphone);
            else note += wstring(note.empty() ? L"" : L" ") + tr(L"The microphone could not be used.", L"Mikrofon tidak bisa dipakai.");
        }

        const wchar_t *encoder = tr(L"The video encoder of Windows cannot be started", L"Pembuat video Windows tidak bisa dijalankan");
        Com<IMFSinkWriter> out;
        Com<IMFMediaType> vo, vi, ao, ai;
        DWORD video = 0, audio = 0;
        need(MFCreateSinkWriterFromURL(s.file.c_str(), nullptr, nullptr, &out), tr(L"The video file cannot be created", L"File video tidak bisa dibuat"));
        need(MFCreateMediaType(&vo), encoder);
        vo->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video);
        vo->SetGUID(MF_MT_SUBTYPE, MFVideoFormat_H264);
        vo->SetUINT32(MF_MT_AVG_BITRATE, static_cast<UINT32>(std::max(1500000., std::min(20000000., w * h * 4.))));
        vo->SetUINT32(MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive);
        MFSetAttributeSize(vo.p, MF_MT_FRAME_SIZE, w, h);
        MFSetAttributeRatio(vo.p, MF_MT_FRAME_RATE, FPS, 1);
        MFSetAttributeRatio(vo.p, MF_MT_PIXEL_ASPECT_RATIO, 1, 1);
        need(out->AddStream(vo.p, &video), encoder);
        need(MFCreateMediaType(&vi), encoder);
        vi->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video);
        vi->SetGUID(MF_MT_SUBTYPE, MFVideoFormat_RGB32);
        vi->SetUINT32(MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive);
        vi->SetUINT32(MF_MT_DEFAULT_STRIDE, w * 4);
        MFSetAttributeSize(vi.p, MF_MT_FRAME_SIZE, w, h);
        MFSetAttributeRatio(vi.p, MF_MT_FRAME_RATE, FPS, 1);
        MFSetAttributeRatio(vi.p, MF_MT_PIXEL_ASPECT_RATIO, 1, 1);
        need(out->SetInputMediaType(video, vi.p, nullptr), encoder);
        if (!inputs.empty()) {
            need(MFCreateMediaType(&ao), encoder);
            ao->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Audio);
            ao->SetGUID(MF_MT_SUBTYPE, MFAudioFormat_AAC);
            ao->SetUINT32(MF_MT_AUDIO_BITS_PER_SAMPLE, 16);
            ao->SetUINT32(MF_MT_AUDIO_SAMPLES_PER_SECOND, RATE);
            ao->SetUINT32(MF_MT_AUDIO_NUM_CHANNELS, 2);
            ao->SetUINT32(MF_MT_AUDIO_AVG_BYTES_PER_SECOND, 20000);
            need(out->AddStream(ao.p, &audio), encoder);
            need(MFCreateMediaType(&ai), encoder);
            WAVEFORMATEX f{WAVE_FORMAT_PCM, 2, RATE, RATE * 4, 4, 16, 0};
            need(MFInitMediaTypeFromWaveFormatEx(ai.p, &f, sizeof f), encoder);
            need(out->SetInputMediaType(audio, ai.p, nullptr), encoder);
        }
        need(out->BeginWriting(), encoder);

        LARGE_INTEGER freq, begin, now;
        QueryPerformanceFrequency(&freq);
        QueryPerformanceCounter(&begin);
        auto clock = [&] {
            QueryPerformanceCounter(&now);
            LONGLONG d = now.QuadPart - begin.QuadPart;
            return d / freq.QuadPart * SECOND + d % freq.QuadPart * SECOND / freq.QuadPart;
        };
        const LONGLONG delay = SECOND / 10;
        LONGLONG frame = 0, sound = 0;  // the number of the next frame and of the next sound sample
        std::vector<int> sum;
        std::vector<short> pcm;
        while (!stop) {
            if (s.window && !IsWindow(s.window)) {
                note = tr(L"The window was closed, so the recording ended.", L"Jendelanya ditutup, jadi rekaman berhenti.");
                break;
            }
            canvas.draw(s);
            LONGLONG t = clock();
            frame = std::max(frame, t * FPS / SECOND);  // a slow computer skips frames, the time stays right
            write(out.p, video, canvas.pixels, w * h * 4, frame * SECOND / FPS, SECOND / FPS);
            frame++;
            if (!inputs.empty()) {
                for (auto *i : inputs) i->read();
                LONGLONG n = std::max<LONGLONG>(0, (t - delay) * RATE / SECOND - sound);
                if (n >= RATE / 100) {
                    sum.assign(n * 2, 0);
                    for (auto *i : inputs) i->mix(sum);
                    pcm.resize(n * 2);
                    for (size_t i = 0; i < pcm.size(); i++) pcm[i] = static_cast<short>(std::max(-32768, std::min(32767, sum[i])));
                    write(out.p, audio, pcm.data(), static_cast<DWORD>(n * 4), sound * SECOND / RATE, n * SECOND / RATE);
                    sound += n;
                }
            }
            length = t;
            LONGLONG wait = frame * SECOND / FPS - clock();
            if (wait > 0) Sleep(static_cast<DWORD>(wait / 10000));
        }
        need(out->Finalize(), tr(L"The video could not be finished", L"Video tidak bisa diselesaikan"));
    }
};

// ---- Window -----------------------------------------------------------------------------------------------------------

enum { SOURCE = 100, REFRESH, TEXT, PICTURE, NO_PICTURE, COMPUTER, MICROPHONE, RECORD, FOLDER };
static const COLORREF BACK = RGB(5, 8, 22), CARD = RGB(17, 24, 39), CYAN = RGB(0, 229, 255), WHITE = RGB(248, 250, 252), GREY = RGB(148, 163, 184), RED = RGB(239, 68, 68);

struct Source { wstring name; HWND window; RECT area; };
static std::vector<Source> sources;
static Recorder recorder;
static HWND main_window, status_line, picture_line;
static HFONT font_text, font_big;
static HBRUSH brush_back, brush_card;
static wstring picture_file, last_file;
static int dpi = 96;
static int px(int v) { return MulDiv(v, dpi, 96); }
static HWND item(int id) { return GetDlgItem(main_window, id); }

static wstring videos_folder() {
    PWSTR p = nullptr;
    wstring dir = SUCCEEDED(SHGetKnownFolderPath(FOLDERID_Videos, KF_FLAG_CREATE, nullptr, &p)) ? p : L".";
    CoTaskMemFree(p);
    dir += L"\\NEX Studio";
    CreateDirectoryW(dir.c_str(), nullptr);
    return dir;
}

static wstring new_file() {
    SYSTEMTIME t;
    GetLocalTime(&t);
    wchar_t name[64];
    swprintf(name, 64, L"\\NEX %04d-%02d-%02d %02d.%02d.%02d.mp4", t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute, t.wSecond);
    return videos_folder() + name;
}

static BOOL CALLBACK add_screen(HMONITOR m, HDC, LPRECT, LPARAM) {
    MONITORINFO i{};
    i.cbSize = sizeof i;
    GetMonitorInfo(m, &i);
    int n = static_cast<int>(sources.size()) + 1;
    wchar_t name[96];
    swprintf(name, 96, L"%ls %d (%ld x %ld)", tr(L"Whole screen", L"Seluruh layar"), n, i.rcMonitor.right - i.rcMonitor.left, i.rcMonitor.bottom - i.rcMonitor.top);
    sources.push_back({name, nullptr, i.rcMonitor});
    return TRUE;
}

static BOOL CALLBACK add_window(HWND w, LPARAM) {
    wchar_t title[200];
    DWORD hidden = 0;
    DwmGetWindowAttribute(w, DWMWA_CLOAKED, &hidden, sizeof hidden);
    if (w == main_window || !IsWindowVisible(w) || hidden || GetWindow(w, GW_OWNER) || (GetWindowLongPtr(w, GWL_EXSTYLE) & WS_EX_TOOLWINDOW)) return TRUE;
    if (w == GetShellWindow() || !GetWindowText(w, title, 200)) return TRUE;
    sources.push_back({tr(L"Window: ", L"Jendela: ") + wstring(title), w, {}});
    return TRUE;
}

static void find_sources() {
    sources.clear();
    EnumDisplayMonitors(nullptr, nullptr, add_screen, 0);
    EnumWindows(add_window, 0);
}

static void refresh() {
    LRESULT was = SendMessage(item(SOURCE), CB_GETCURSEL, 0, 0);
    HWND window = was > 0 && was < static_cast<LRESULT>(sources.size()) ? sources[was].window : nullptr;
    find_sources();
    SendMessage(item(SOURCE), CB_RESETCONTENT, 0, 0);
    size_t select = 0;
    for (size_t i = 0; i < sources.size(); i++) {
        SendMessage(item(SOURCE), CB_ADDSTRING, 0, reinterpret_cast<LPARAM>(sources[i].name.c_str()));
        if (window && sources[i].window == window) select = i;
    }
    SendMessage(item(SOURCE), CB_SETCURSEL, select, 0);
}

static void say(const wstring &text) { SetWindowText(status_line, text.c_str()); }

static void show_state() {
    bool on = recorder.running;
    for (int id : {SOURCE, REFRESH, TEXT, PICTURE, NO_PICTURE, COMPUTER, MICROPHONE}) EnableWindow(item(id), !on);
    InvalidateRect(item(RECORD), nullptr, TRUE);
}

static void toggle() {
    if (recorder.running) {
        recorder.stop = true;
        say(tr(L"Saving the video...", L"Menyimpan video..."));
        return;
    }
    if (recorder.thread.joinable()) recorder.thread.join();
    LRESULT i = SendMessage(item(SOURCE), CB_GETCURSEL, 0, 0);
    if (i < 0 || i >= static_cast<LRESULT>(sources.size())) return;
    Settings s;
    s.window = sources[i].window;
    s.area = sources[i].area;
    wchar_t text[300];
    GetDlgItemText(main_window, TEXT, text, 300);
    s.text = text;
    s.picture = picture_file;
    s.computer = IsDlgButtonChecked(main_window, COMPUTER);
    s.microphone = IsDlgButtonChecked(main_window, MICROPHONE);
    s.file = last_file = new_file();
    recorder.start(s, main_window);
    SetTimer(main_window, 1, 250, nullptr);
    show_state();
}

static void ended() {
    KillTimer(main_window, 1);
    if (recorder.thread.joinable()) recorder.thread.join();
    if (recorder.error.empty()) {
        say(tr(L"Saved: ", L"Tersimpan: ") + last_file.substr(last_file.rfind(L'\\') + 1) + (recorder.note.empty() ? L"" : L"\n" + recorder.note));
    } else {
        say(recorder.error);
        DeleteFile(last_file.c_str());  // only the unusable file of this recording
    }
    show_state();
}

static void choose_picture() {
    wchar_t file[MAX_PATH] = L"";
    OPENFILENAME o{};
    o.lStructSize = sizeof o;
    o.hwndOwner = main_window;
    o.lpstrFilter = L"PNG, JPG, BMP, GIF\0*.png;*.jpg;*.jpeg;*.bmp;*.gif\0";
    o.lpstrFile = file;
    o.nMaxFile = MAX_PATH;
    o.Flags = OFN_FILEMUSTEXIST | OFN_HIDEREADONLY | OFN_NOCHANGEDIR;
    if (!GetOpenFileName(&o)) return;
    picture_file = file;
    SetWindowText(picture_line, picture_file.substr(picture_file.rfind(L'\\') + 1).c_str());
}

static HWND add(const wchar_t *kind, const wchar_t *text, DWORD style, int id, int x, int y, int w, int h) {
    HWND c = CreateWindowEx(0, kind, text, WS_CHILD | WS_VISIBLE | style, px(x), px(y), px(w), px(h), main_window, reinterpret_cast<HMENU>(static_cast<INT_PTR>(id)), GetModuleHandle(nullptr), nullptr);
    SendMessage(c, WM_SETFONT, reinterpret_cast<WPARAM>(font_text), TRUE);
    return c;
}

static void build() {
    const DWORD tab = WS_TABSTOP, button = WS_TABSTOP | BS_OWNERDRAW;
    add(L"STATIC", tr(L"What to record", L"Yang direkam"), 0, 0, 24, 20, 300, 20);
    add(L"COMBOBOX", L"", tab | CBS_DROPDOWNLIST | WS_VSCROLL, SOURCE, 24, 42, 348, 300);
    add(L"BUTTON", tr(L"Refresh", L"Segarkan"), button, REFRESH, 384, 41, 92, 28);
    add(L"STATIC", tr(L"Text on the video (optional)", L"Teks di video (boleh kosong)"), 0, 0, 24, 88, 300, 20);
    SendMessage(add(L"EDIT", L"", tab | WS_BORDER | ES_AUTOHSCROLL, TEXT, 24, 110, 452, 26), EM_LIMITTEXT, 200, 0);
    add(L"BUTTON", tr(L"Add picture", L"Tambah gambar"), button, PICTURE, 24, 154, 130, 30);
    add(L"BUTTON", tr(L"Remove", L"Hapus"), button, NO_PICTURE, 166, 154, 80, 30);
    picture_line = add(L"STATIC", tr(L"No picture", L"Tanpa gambar"), SS_ENDELLIPSIS, 0, 258, 160, 218, 20);
    add(L"BUTTON", tr(L"Computer sound", L"Suara komputer"), tab | BS_AUTOCHECKBOX, COMPUTER, 24, 202, 200, 24);
    add(L"BUTTON", tr(L"Microphone", L"Mikrofon"), tab | BS_AUTOCHECKBOX, MICROPHONE, 258, 202, 200, 24);
    // The classic look of the boxes takes the colours of the window.
    for (int id : {COMPUTER, MICROPHONE}) SetWindowTheme(item(id), L"", L"");
    CheckDlgButton(main_window, COMPUTER, BST_CHECKED);
    SendMessage(add(L"BUTTON", L"", button, RECORD, 24, 246, 324, 52), WM_SETFONT, reinterpret_cast<WPARAM>(font_big), TRUE);
    add(L"BUTTON", tr(L"Open folder", L"Buka folder"), button, FOLDER, 360, 246, 116, 52);
    status_line = add(L"STATIC", tr(L"Ready. Ctrl+R starts and stops while this window is in front.", L"Siap. Ctrl+R mulai dan berhenti selama jendela ini di depan."), 0, 0, 24, 314, 452, 44);
    refresh();
}

static void paint_button(const DRAWITEMSTRUCT *d) {
    bool record = d->CtlID == RECORD, on = recorder.running, off = d->itemState & ODS_DISABLED;
    COLORREF fill = !record ? CARD : on ? RED : CYAN;
    if (d->itemState & ODS_SELECTED) fill = RGB(GetRValue(fill) * 3 / 4, GetGValue(fill) * 3 / 4, GetBValue(fill) * 3 / 4);
    FillRect(d->hDC, &d->rcItem, brush_back);
    HBRUSH b = CreateSolidBrush(fill);
    HPEN p = CreatePen(PS_SOLID, px(1), d->itemState & ODS_FOCUS ? WHITE : record ? fill : RGB(51, 65, 85));
    HGDIOBJ b0 = SelectObject(d->hDC, b), p0 = SelectObject(d->hDC, p);
    RECT r = d->rcItem;
    RoundRect(d->hDC, r.left, r.top, r.right, r.bottom, px(12), px(12));
    wchar_t text[80];
    GetWindowText(d->hwndItem, text, 80);
    wstring label = !record ? text : on ? tr(L"Stop  (Ctrl+R)", L"Berhenti  (Ctrl+R)") : tr(L"Record  (Ctrl+R)", L"Rekam  (Ctrl+R)");
    SetBkMode(d->hDC, TRANSPARENT);
    SetTextColor(d->hDC, off ? GREY : record ? BACK : WHITE);
    HGDIOBJ f0 = SelectObject(d->hDC, record ? font_big : font_text);
    DrawText(d->hDC, label.c_str(), -1, &r, DT_CENTER | DT_VCENTER | DT_SINGLELINE);
    SelectObject(d->hDC, f0);
    SelectObject(d->hDC, b0);
    SelectObject(d->hDC, p0);
    DeleteObject(b);
    DeleteObject(p);
}

static LRESULT CALLBACK handle(HWND w, UINT m, WPARAM a, LPARAM b) {
    switch (m) {
    case WM_CREATE:
        main_window = w;
        build();
        return 0;
    case WM_COMMAND:
        switch (LOWORD(a)) {
        case RECORD: toggle(); break;
        case REFRESH: refresh(); break;
        case PICTURE: choose_picture(); break;
        case NO_PICTURE:
            picture_file.clear();
            SetWindowText(picture_line, tr(L"No picture", L"Tanpa gambar"));
            break;
        case FOLDER: ShellExecute(w, L"open", videos_folder().c_str(), nullptr, nullptr, SW_SHOWNORMAL); break;
        }
        return 0;
    case WM_TIMER:
        if (recorder.running && !recorder.stop) {
            int s = static_cast<int>(recorder.length / SECOND);
            wchar_t text[80];
            swprintf(text, 80, L"%ls %02d:%02d:%02d", tr(L"Recording", L"Merekam"), s / 3600, s / 60 % 60, s % 60);
            say(text);
        }
        return 0;
    case WM_APP: ended(); return 0;
    case WM_DRAWITEM: paint_button(reinterpret_cast<const DRAWITEMSTRUCT *>(b)); return TRUE;
    case WM_CTLCOLORSTATIC:
    case WM_CTLCOLORBTN:
        SetTextColor(reinterpret_cast<HDC>(a), WHITE);
        SetBkColor(reinterpret_cast<HDC>(a), BACK);
        return reinterpret_cast<LRESULT>(brush_back);
    case WM_CTLCOLOREDIT:
    case WM_CTLCOLORLISTBOX:
        SetTextColor(reinterpret_cast<HDC>(a), WHITE);
        SetBkColor(reinterpret_cast<HDC>(a), CARD);
        return reinterpret_cast<LRESULT>(brush_card);
    case WM_CLOSE:
    case WM_ENDSESSION:
        if (m == WM_ENDSESSION && !a) return 0;
        // Finish the file first, or it could not be played.
        recorder.stop = true;
        if (recorder.thread.joinable()) recorder.thread.join();
        DestroyWindow(w);
        return 0;
    case WM_DESTROY: PostQuitMessage(0); return 0;
    }
    return DefWindowProc(w, m, a, b);
}

// nex-studio.exe --record FILE SECONDS [--window TITLE] [--text TEXT] [--picture FILE] [--microphone]: for the tests.
static int record_once(int n, wchar_t **v) {
    AttachConsole(ATTACH_PARENT_PROCESS);
    Settings s;
    s.file = v[2];
    double seconds = _wtof(v[3]);
    find_sources();
    if (sources.empty()) return 3;
    s.area = sources[0].area;
    for (int i = 4; i < n; i++) {
        wstring k = v[i], value = i + 1 < n ? v[i + 1] : L"";
        if (k == L"--microphone") s.microphone = true;
        else if (k == L"--text") s.text = value, i++;
        else if (k == L"--picture") s.picture = value, i++;
        else if (k == L"--window") {
            i++;
            for (auto &x : sources) if (x.window && x.name.find(value) != wstring::npos) s.window = x.window;
            if (!s.window) return 4;
        }
    }
    recorder.start(s, nullptr);
    for (int i = 0; i < seconds * 20 && recorder.running; i++) Sleep(50);
    recorder.stop = true;
    recorder.thread.join();
    // A program with a window has no output of its own, so the result goes next to the video.
    if (FILE *f = _wfopen((s.file + L".txt").c_str(), L"w, ccs=UTF-8")) {
        fwprintf(f, L"%ls\n%ls\n", recorder.error.c_str(), recorder.note.c_str());
        fclose(f);
    }
    return recorder.error.empty() ? 0 : 1;
}

int WINAPI wWinMain(HINSTANCE app, HINSTANCE, PWSTR, int show) {
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    ULONG_PTR gdi;
    Gdiplus::GdiplusStartupInput input;
    Gdiplus::GdiplusStartup(&gdi, &input, nullptr);
    int n = 0;
    wchar_t **v = CommandLineToArgvW(GetCommandLine(), &n);
    if (n >= 4 && wstring(v[1]) == L"--record") return record_once(n, v);

    INITCOMMONCONTROLSEX controls{sizeof controls, ICC_STANDARD_CLASSES};
    InitCommonControlsEx(&controls);
    dpi = GetDpiForSystem();
    brush_back = CreateSolidBrush(BACK);
    brush_card = CreateSolidBrush(CARD);
    font_text = CreateFont(-px(14), 0, 0, 0, FW_NORMAL, 0, 0, 0, DEFAULT_CHARSET, 0, 0, CLEARTYPE_QUALITY, 0, L"Segoe UI");
    font_big = CreateFont(-px(18), 0, 0, 0, FW_BOLD, 0, 0, 0, DEFAULT_CHARSET, 0, 0, CLEARTYPE_QUALITY, 0, L"Segoe UI");
    WNDCLASSEX c{};
    c.cbSize = sizeof c;
    c.lpfnWndProc = handle;
    c.hInstance = app;
    c.hIcon = c.hIconSm = LoadIcon(app, MAKEINTRESOURCE(1));
    c.hCursor = LoadCursor(nullptr, IDC_ARROW);
    c.hbrBackground = brush_back;
    c.lpszClassName = L"NexStudio";
    RegisterClassEx(&c);
    RECT r{0, 0, px(500), px(372)};
    const DWORD style = WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX;
    AdjustWindowRectExForDpi(&r, style, FALSE, 0, dpi);
    HWND w = CreateWindowEx(0, c.lpszClassName, L"NEX Studio", style | WS_CLIPCHILDREN, CW_USEDEFAULT, CW_USEDEFAULT, r.right - r.left, r.bottom - r.top, nullptr, nullptr, app, nullptr);
    if (!w) return 2;
    BOOL dark = TRUE;
    DwmSetWindowAttribute(w, 20 /* DWMWA_USE_IMMERSIVE_DARK_MODE */, &dark, sizeof dark);
    ShowWindow(w, show);
    ACCEL key{FCONTROL | FVIRTKEY, 'R', RECORD};
    HACCEL keys = CreateAcceleratorTable(&key, 1);
    MSG m;
    while (GetMessage(&m, nullptr, 0, 0) > 0) {
        if (TranslateAccelerator(w, keys, &m) || IsDialogMessage(w, &m)) continue;
        TranslateMessage(&m);
        DispatchMessage(&m);
    }
    return 0;
}
