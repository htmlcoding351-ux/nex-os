// NEX Studio for Windows: scenes of a screen or window, webcam, text and picture, mixed with sound into an MP4 file, a live stream or both.
// Uses only what Windows 10 and 11 bring along (GDI, WASAPI, Media Foundation), so it is one file without an installer.
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#define NOMINMAX
#define _WIN32_WINNT 0x0A00
#include "scale.h"
#include "live.h"  // before windows.h, for the newer network functions
#include <windows.h>
#include <windowsx.h>
#include <wincred.h>
#include <commctrl.h>
#include <commdlg.h>
#include <dwmapi.h>
#include <gdiplus.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <mftransform.h>
#include <mferror.h>
#include <codecapi.h>
#include <d3d11.h>
#include <dxgi1_2.h>
#include <strmif.h>  // ICodecAPI
#include <wmcodecdsp.h>
#include <mmdeviceapi.h>
#define Network NetworkPort  // MinGW has this name twice
#include <endpointvolume.h>
#undef Network
#include <audioclient.h>  // after the headers of Media Foundation, or MinGW reports double definitions
#include <shellapi.h>
#include <shlobj.h>
#include <uxtheme.h>
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdio>
#include <deque>
#include <map>
#include <memory>
#include <mutex>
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

static const int RATE = 48000, PREVIEW_W = 480, PREVIEW_H = 270;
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
    void reset() {
        if (p) p->Release();
        p = nullptr;
    }
};

struct Failure { const wchar_t *what; HRESULT code; };
static void need(HRESULT hr, const wchar_t *what) { if (FAILED(hr)) throw Failure{what, hr}; }

// Where something lies in the video, as parts of its width and height. Size is the width, and for text the height of the
// letters; 0 means the usual place.
struct Place { double x = 0, y = 0, size = 0; };

struct Extra {  // one more window in the picture
    HWND window = nullptr;
    wstring name;
    Place at;
};

struct Scene {
    HWND window = nullptr;  // null: the area of a screen
    RECT area{};
    wstring source, text, picture;  // source: the name in the list, to find it again
    bool camera = false;
    bool stage = false;  // the virtual screen: nothing of the computer, only what was put on it
    Place text_at, picture_at, camera_at;
    std::vector<Extra> extras;
};
static const size_t MOST_EXTRAS = 4;

// The things that can be moved. Windows are WINDOWS, WINDOWS + 1, ...
enum Thing { NOTHING = -1, WORDS, PHOTO, FACE, WINDOWS };
struct Box { int thing; double x, y, w, h, size; };  // what the last picture had, from the back to the front

static Place *place_of(Scene &s, int thing) {
    if (thing >= WINDOWS) return thing - WINDOWS < static_cast<int>(s.extras.size()) ? &s.extras[thing - WINDOWS].at : nullptr;
    return thing == WORDS ? &s.text_at : thing == PHOTO ? &s.picture_at : thing == FACE ? &s.camera_at : nullptr;
}

struct Options {
    int size = 0;  // 0: as large as the source, else the height (720 or 1080)
    int fps = 30;
    bool computer = true, microphone = false, gate = true;
    int computer_volume = 100, microphone_volume = 100;  // per cent, up to 200
    wstring microphone_id;  // empty: the one Windows prefers
    bool own_format = false;  // for the tests: as if Windows could not convert the sound of the microphone
};

#include "sound.h"

// ---- Webcam -----------------------------------------------------------------------------------------------------------

// Has a thread of its own, because a camera answers slowly. It is on only while the scene that is shown uses it.
struct Camera {
    std::thread thread;
    std::atomic<bool> stop{false}, failed{false};
    std::mutex lock;
    std::vector<BYTE> pixels;
    int w = 0, h = 0;

    void start() {
        if (thread.joinable()) return;
        stop = failed = false;
        thread = std::thread([this] {
            CoInitializeEx(nullptr, COINIT_MULTITHREADED);
            if (!run() && !stop) failed = true;
            CoUninitialize();
        });
    }
    void end() {
        stop = true;
        if (thread.joinable()) thread.join();
        std::lock_guard<std::mutex> l(lock);
        w = h = 0;
    }
    ~Camera() { end(); }

    bool run() {
        Com<IMFAttributes> want, how;
        Com<IMFMediaSource> source;
        Com<IMFSourceReader> reader;
        Com<IMFMediaType> type, real;
        IMFActivate **found = nullptr;
        UINT32 count = 0;
        if (FAILED(MFCreateAttributes(&want, 1))) return false;
        want->SetGUID(MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE, MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE_VIDCAP_GUID);
        if (FAILED(MFEnumDeviceSources(want.p, &found, &count)) || !count) return false;
        found[0]->ActivateObject(IID_PPV_ARGS(&source));
        for (UINT32 i = 0; i < count; i++) found[i]->Release();
        CoTaskMemFree(found);
        if (!source) return false;
        const DWORD video = static_cast<DWORD>(MF_SOURCE_READER_FIRST_VIDEO_STREAM);
        MFCreateAttributes(&how, 1);
        how->SetUINT32(MF_SOURCE_READER_ENABLE_VIDEO_PROCESSING, TRUE);
        bool ok = SUCCEEDED(MFCreateSourceReaderFromMediaSource(source.p, how.p, &reader)) && SUCCEEDED(MFCreateMediaType(&type));
        if (ok) {
            type->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video);
            type->SetGUID(MF_MT_SUBTYPE, MFVideoFormat_RGB32);
            ok = SUCCEEDED(reader->SetCurrentMediaType(video, nullptr, type.p)) && SUCCEEDED(reader->GetCurrentMediaType(video, &real));
        }
        UINT32 cw = 0, ch = 0, step = 0;
        if (ok) ok = SUCCEEDED(MFGetAttributeSize(real.p, MF_MT_FRAME_SIZE, &cw, &ch)) && cw && ch;
        LONG stride = ok && SUCCEEDED(real->GetUINT32(MF_MT_DEFAULT_STRIDE, &step)) ? static_cast<LONG>(step) : static_cast<LONG>(cw * 4);
        while (ok && !stop) {
            Com<IMFSample> sample;
            Com<IMFMediaBuffer> buffer;
            DWORD flags = 0, size = 0;
            BYTE *data;
            ok = SUCCEEDED(reader->ReadSample(video, 0, nullptr, &flags, nullptr, &sample)) && !(flags & (MF_SOURCE_READERF_ERROR | MF_SOURCE_READERF_ENDOFSTREAM));
            if (!ok || !sample || FAILED(sample->ConvertToContiguousBuffer(&buffer)) || FAILED(buffer->Lock(&data, nullptr, &size))) continue;
            size_t line = static_cast<size_t>(std::abs(stride));
            if (size >= line * ch && line >= cw * 4) {
                std::lock_guard<std::mutex> l(lock);
                pixels.resize(cw * 4 * ch);
                for (UINT32 y = 0; y < ch; y++) memcpy(&pixels[y * cw * 4], data + (stride < 0 ? ch - 1 - y : y) * line, cw * 4);
                w = static_cast<int>(cw);
                h = static_cast<int>(ch);
            }
            buffer->Unlock();
        }
        source->Shutdown();
        return ok;
    }
};

// ---- Picture ----------------------------------------------------------------------------------------------------------

static RECT window_frame(HWND w) {
    RECT r{};
    if (FAILED(DwmGetWindowAttribute(w, DWMWA_EXTENDED_FRAME_BOUNDS, &r, sizeof r)) || r.right <= r.left) GetWindowRect(w, &r);
    return r;
}

static SIZE size_of(const Scene &s) {
    RECT r = s.window ? window_frame(s.window) : s.area;
    return {r.right - r.left, r.bottom - r.top};
}

#include "screen.h"

// Sleep() wakes up only 64 times a second, which made 60 pictures per second impossible and 30 uneven.
struct Nap {
    HANDLE timer = CreateWaitableTimerExW(nullptr, nullptr, 2 /* CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, Windows 10 1803 */, TIMER_ALL_ACCESS);
    ~Nap() { if (timer) CloseHandle(timer); }
    void wait(LONGLONG t) const {
        LARGE_INTEGER when;
        when.QuadPart = -t;
        if (timer && SetWaitableTimer(timer, &when, 0, nullptr, nullptr, FALSE)) WaitForSingleObject(timer, INFINITE);
        else Sleep(static_cast<DWORD>(t / 10000));
    }
};

#include "grab.h"

struct Canvas {
    Duplicate fast;
    int w, h;
    std::unique_ptr<Canvas> full;  // the source in its own size, when the video has another one
    std::unique_ptr<Scaler> scaler;
    HDC screen = GetDC(nullptr), dc = CreateCompatibleDC(screen);
    HBITMAP bitmap = nullptr;
    HGDIOBJ old = nullptr;
    BYTE *pixels = nullptr;
    struct Sprite {  // a text or a picture, made again only when it changes
        std::unique_ptr<Gdiplus::Bitmap> bitmap;
        wstring of;
        double w = 0, h = 0;
    } words, photo;
    std::vector<std::unique_ptr<Grab>> grabs;
    std::vector<Box> boxes;

    Canvas(int w, int h) : w(w), h(h) {
        BITMAPINFO b{};
        b.bmiHeader = {sizeof(BITMAPINFOHEADER), w, -h, 1, 32, BI_RGB, 0, 0, 0, 0, 0};
        bitmap = CreateDIBSection(dc, &b, DIB_RGB_COLORS, reinterpret_cast<void **>(&pixels), nullptr, 0);
        if (!bitmap) {
            DeleteDC(dc);
            ReleaseDC(nullptr, screen);
            throw Failure{tr(L"Not enough memory for the picture", L"Memori tidak cukup untuk gambar"), E_OUTOFMEMORY};
        }
        old = SelectObject(dc, bitmap);
        SetStretchBltMode(dc, HALFTONE);
        SetBrushOrgEx(dc, 0, 0, nullptr);
    }
    Canvas(const Canvas &) = delete;
    Canvas &operator=(const Canvas &) = delete;
    ~Canvas() {
        SelectObject(dc, old);
        DeleteObject(bitmap);
        DeleteDC(dc);
        ReleaseDC(nullptr, screen);
    }

    void put(const Sprite &p, double x, double y) {
        Gdiplus::Graphics(dc).DrawImage(p.bitmap.get(), static_cast<INT>(std::lround(x)), static_cast<INT>(std::lround(y)), static_cast<INT>(p.bitmap->GetWidth()), static_cast<INT>(p.bitmap->GetHeight()));
    }

    void draw_photo(const Scene &s) {  // usually top right, at most a quarter of the video
        using namespace Gdiplus;
        wstring key = s.picture + L"\n" + std::to_wstring(s.picture_at.size);
        if (photo.of != key) {
            photo = {};
            photo.of = key;
            Image image(s.picture.c_str());
            if (image.GetLastStatus() == Ok && image.GetWidth() && image.GetHeight()) {
                double iw = image.GetWidth(), ih = image.GetHeight();
                double k = s.picture_at.size > 0 ? s.picture_at.size * w / iw : std::min({1., w / 4. / iw, h / 4. / ih});
                photo.w = std::max(4., iw * k);
                photo.h = std::max(4., ih * k);
                photo.bitmap = std::make_unique<Bitmap>(static_cast<INT>(std::ceil(photo.w)), static_cast<INT>(std::ceil(photo.h)), PixelFormat32bppPARGB);
                Graphics g(photo.bitmap.get());
                g.SetInterpolationMode(InterpolationModeHighQualityBicubic);
                g.DrawImage(&image, RectF(0, 0, static_cast<REAL>(photo.w), static_cast<REAL>(photo.h)));
            }
        }
        if (!photo.bitmap) return;
        double x = s.picture_at.size > 0 ? s.picture_at.x * w : w - photo.w - h / 40., y = s.picture_at.size > 0 ? s.picture_at.y * h : h / 40.;
        put(photo, x, y);
        boxes.push_back({PHOTO, x / w, y / h, photo.w / w, photo.h / h, photo.w / w});
    }

    void draw_words(const Scene &s) {  // usually bottom left, white with a dark edge
        using namespace Gdiplus;
        const double size = s.text_at.size > 0 ? std::max(8., s.text_at.size * h) : std::max(16., h / 18.), edge = std::ceil(size / 7);
        wstring key = s.text + L"\n" + std::to_wstring(size);
        if (words.of != key) {
            words = {};
            words.of = key;
            FontFamily font(L"Segoe UI");
            GraphicsPath path;
            path.AddString(s.text.c_str(), -1, font.IsAvailable() ? &font : FontFamily::GenericSansSerif(), FontStyleBold, static_cast<REAL>(size),
                           PointF(static_cast<REAL>(edge), static_cast<REAL>(edge)), nullptr);
            RectF ink;
            path.GetBounds(&ink);
            words.w = std::max<double>(size / 2, ink.GetRight() + edge);
            words.h = size * 1.4 + edge;
            words.bitmap = std::make_unique<Bitmap>(static_cast<INT>(std::min(12000., std::ceil(words.w))), static_cast<INT>(std::ceil(words.h + edge)), PixelFormat32bppPARGB);
            Graphics g(words.bitmap.get());
            g.SetSmoothingMode(SmoothingModeAntiAlias);
            Pen dark(Color(255, 5, 8, 22), static_cast<REAL>(size / 7));
            dark.SetLineJoin(LineJoinRound);
            SolidBrush white(Color(255, 255, 255, 255));
            g.DrawPath(&dark, &path);
            g.FillPath(&white, &path);
        }
        double x = s.text_at.size > 0 ? s.text_at.x * w : h / 40. - edge, y = s.text_at.size > 0 ? s.text_at.y * h : h - size * 1.9 - edge;
        put(words, x, y);
        boxes.push_back({WORDS, x / w, y / h, words.w / w, words.h / h, size / h});
    }

    void draw_extras(const Scene &s) {
        for (size_t i = 0; i < grabs.size();) {
            bool used = false;
            for (auto &e : s.extras) used = used || e.window == grabs[i]->window;
            if (used && IsWindow(grabs[i]->window)) i++;
            else grabs.erase(grabs.begin() + static_cast<std::ptrdiff_t>(i));
        }
        for (size_t i = 0; i < s.extras.size(); i++) {
            const Extra &e = s.extras[i];
            if (!e.window || !IsWindow(e.window)) continue;
            auto g = std::find_if(grabs.begin(), grabs.end(), [&](const std::unique_ptr<Grab> &x) { return x->window == e.window; });
            bool fresh = g == grabs.end();
            if (fresh) grabs.push_back(std::make_unique<Grab>(e.window)), g = grabs.end() - 1;
            RECT f = window_frame(e.window);
            double shape = IsIconic(e.window) || f.right <= f.left || f.bottom <= f.top ? 9 / 16. : static_cast<double>(f.bottom - f.top) / (f.right - f.left);
            double ew = std::max(16., e.at.size * w), eh = std::max(16., ew * shape);
            RECT r{static_cast<LONG>(std::lround(e.at.x * w)), static_cast<LONG>(std::lround(e.at.y * h)), 0, 0};
            r.right = r.left + static_cast<LONG>(ew);
            r.bottom = r.top + static_cast<LONG>(eh);
            if (fresh) (*g)->first(r.right - r.left, r.bottom - r.top);
            (*g)->draw(dc, r);
            draw_pointer(e.window, f, r.left, r.top, ew / std::max<LONG>(1, f.right - f.left));
            boxes.push_back({WINDOWS + static_cast<int>(i), e.at.x, e.at.y, ew / w, eh / h, e.at.size});
        }
    }

    // window: null for a screen; the pointer belongs to a window only while that is the one in use.
    void draw_pointer(HWND window, const RECT &frame, int tx, int ty, double k) {
        CURSORINFO c{};
        c.cbSize = sizeof c;
        if (!GetCursorInfo(&c) || !(c.flags & CURSOR_SHOWING) || (window && GetForegroundWindow() != window) || !PtInRect(&frame, c.ptScreenPos)) return;
        ICONINFO i{};
        if (!GetIconInfo(c.hCursor, &i)) return;
        DrawIconEx(dc, tx + static_cast<int>((c.ptScreenPos.x - frame.left) * k) - static_cast<int>(i.xHotspot),
                   ty + static_cast<int>((c.ptScreenPos.y - frame.top) * k) - static_cast<int>(i.yHotspot), c.hCursor, 0, 0, 0, nullptr, DI_NORMAL);
        if (i.hbmMask) DeleteObject(i.hbmMask);
        if (i.hbmColor) DeleteObject(i.hbmColor);
    }

    void draw(const Scene &s, Camera &camera) {
        SIZE from = size_of(s);
        boxes.clear();
        if (s.stage) {
            RECT all{0, 0, w, h};
            HBRUSH b = CreateSolidBrush(RGB(5, 8, 22));
            FillRect(dc, &all, b);
            DeleteObject(b);
        } else if (s.window && (!IsWindow(s.window) || from.cx < 1 || from.cy < 1)) {
            PatBlt(dc, 0, 0, w, h, BLACKNESS);
        } else if (!s.window || !IsIconic(s.window)) {  // a minimised window keeps its last picture
            RECT frame = s.window ? window_frame(s.window) : s.area;
            // Nearly the same size: one to one, which is sharper. Otherwise as large as fits.
            bool same = std::abs(from.cx - w) < 2 && std::abs(from.cy - h) < 2;
            double k = same ? 1 : std::min(static_cast<double>(w) / from.cx, static_cast<double>(h) / from.cy);
            int tw = same ? std::min<int>(w, from.cx) : static_cast<int>(from.cx * k), th = same ? std::min<int>(h, from.cy) : static_cast<int>(from.cy * k);
            int tx = same ? 0 : (w - tw) / 2, ty = same ? 0 : (h - th) / 2;
            if (tw < w || th < h) PatBlt(dc, 0, 0, w, h, BLACKNESS);
            auto copy = [&](HDC source, int x, int y) {
                if (same) BitBlt(dc, 0, 0, tw, th, source, x, y, SRCCOPY | CAPTUREBLT);
                else {
                    int fw = std::max<int>(2, from.cx & ~1), fh = from.cy;
                    if (!scaler || scaler->fw != fw || scaler->fh != fh || scaler->tw != tw || scaler->th != th) {
                        scaler.reset();
                        full.reset();
                        full = std::make_unique<Canvas>(fw, fh);
                        scaler = std::make_unique<Scaler>(fw, fh, tw, th);
                    }
                    BitBlt(full->dc, 0, 0, fw, fh, source, x, y, SRCCOPY | CAPTUREBLT);
                    GdiFlush();
                    scaler->run(full->pixels, pixels + (static_cast<size_t>(ty) * w + tx) * 4, static_cast<size_t>(w) * 4);
                }
            };
            if (!s.window) {
                if (fast.take(frame)) copy(fast.dc, 0, 0);
                else copy(screen, frame.left, frame.top);
            } else {
                RECT outer;
                GetWindowRect(s.window, &outer);
                HDC part = CreateCompatibleDC(screen);
                HBITMAP all = CreateCompatibleBitmap(screen, std::max<int>(1, outer.right - outer.left), std::max<int>(1, outer.bottom - outer.top));
                HGDIOBJ before = SelectObject(part, all);
                if (PrintWindow(s.window, part, PW_RENDERFULLCONTENT)) copy(part, frame.left - outer.left, frame.top - outer.top);
                SelectObject(part, before);
                DeleteObject(all);
                DeleteDC(part);
            }
            draw_pointer(s.window, frame, tx, ty, k);
        }
        draw_extras(s);
        if (s.camera) {  // bottom right, a quarter as wide as the video
            std::lock_guard<std::mutex> l(camera.lock);
            if (camera.w) {
                BITMAPINFO b{};
                b.bmiHeader = {sizeof(BITMAPINFOHEADER), camera.w, -camera.h, 1, 32, BI_RGB, 0, 0, 0, 0, 0};
                bool moved = s.camera_at.size > 0;
                int cw = std::max(16, moved ? static_cast<int>(s.camera_at.size * w) : w / 4), ch = cw * camera.h / camera.w, edge = h / 40;
                int cx = moved ? static_cast<int>(s.camera_at.x * w) : w - cw - edge, cy = moved ? static_cast<int>(s.camera_at.y * h) : h - ch - edge;
                boxes.push_back({FACE, static_cast<double>(cx) / w, static_cast<double>(cy) / h, static_cast<double>(cw) / w, static_cast<double>(ch) / h, static_cast<double>(cw) / w});
                StretchDIBits(dc, cx, cy, cw, ch, 0, 0, camera.w, camera.h, camera.pixels.data(), &b, DIB_RGB_COLORS, SRCCOPY);
            }
        }
        if (!s.picture.empty()) draw_photo(s);
        if (!s.text.empty()) draw_words(s);
        GdiFlush();
    }

    bool save(const wstring &file) {
        CLSID png{0x557cf406, 0x1a04, 0x11d3, {0x9a, 0x73, 0x00, 0x00, 0xf8, 0x1e, 0xf3, 0x2e}};  // the PNG writer of GDI+
        Gdiplus::Bitmap b(w, h, w * 4, PixelFormat32bppRGB, pixels);
        return b.Save(file.c_str(), &png, nullptr) == Gdiplus::Ok;
    }
};

#include "stream.h"

// ---- The video file ---------------------------------------------------------------------------------------------------

struct Writer {
    Com<IMFSinkWriter> out;
    DWORD video = 0, audio = 0;
    int w, h, fps;
    int made = 0;  // pictures
    LONGLONG frame = 0, sound = 0;  // the number of the next frame and of the next sound sample
    LARGE_INTEGER freq, begin;
    LONGLONG paused = 0, pause_began = -1;
    std::unique_ptr<Stream> stream;  // null: only a file

    // Without a file name: only the live stream.
    Writer(const wstring &file, int w, int h, int fps, bool with_sound) : w(w), h(h), fps(fps) {
        QueryPerformanceFrequency(&freq);
        QueryPerformanceCounter(&begin);
        if (file.empty()) return;
        const wchar_t *encoder = tr(L"The video encoder of Windows cannot be started", L"Pembuat video Windows tidak bisa dijalankan");
        Com<IMFMediaType> vo, vi, ao, ai;
        need(MFCreateSinkWriterFromURL(file.c_str(), nullptr, nullptr, &out), tr(L"The video file cannot be created", L"File video tidak bisa dibuat"));
        need(MFCreateMediaType(&vo), encoder);
        vo->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video);
        vo->SetGUID(MF_MT_SUBTYPE, MFVideoFormat_H264);
        vo->SetUINT32(MF_MT_AVG_BITRATE, static_cast<UINT32>(std::max(1500000., std::min(30000000., w * h * (fps > 30 ? 6. : 4.)))));
        vo->SetUINT32(MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive);
        MFSetAttributeSize(vo.p, MF_MT_FRAME_SIZE, w, h);
        MFSetAttributeRatio(vo.p, MF_MT_FRAME_RATE, fps, 1);
        MFSetAttributeRatio(vo.p, MF_MT_PIXEL_ASPECT_RATIO, 1, 1);
        need(out->AddStream(vo.p, &video), encoder);
        need(MFCreateMediaType(&vi), encoder);
        vi->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video);
        vi->SetGUID(MF_MT_SUBTYPE, MFVideoFormat_RGB32);
        vi->SetUINT32(MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive);
        vi->SetUINT32(MF_MT_DEFAULT_STRIDE, w * 4);
        MFSetAttributeSize(vi.p, MF_MT_FRAME_SIZE, w, h);
        MFSetAttributeRatio(vi.p, MF_MT_FRAME_RATE, fps, 1);
        MFSetAttributeRatio(vi.p, MF_MT_PIXEL_ASPECT_RATIO, 1, 1);
        need(out->SetInputMediaType(video, vi.p, nullptr), encoder);
        if (with_sound) {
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
        QueryPerformanceCounter(&begin);
    }

    LONGLONG clock() const {
        LARGE_INTEGER now;
        QueryPerformanceCounter(&now);
        LONGLONG d = now.QuadPart - begin.QuadPart;
        return d / freq.QuadPart * SECOND + d % freq.QuadPart * SECOND / freq.QuadPart;
    }
    // The time in the video: without the pauses.
    LONGLONG time() const { return (pause_began >= 0 ? pause_began : clock()) - paused; }
    void pause(bool on) {
        if (on && pause_began < 0) pause_began = clock();
        if (!on && pause_began >= 0) paused += clock() - pause_began, pause_began = -1;
    }

    void write(DWORD stream, const void *data, DWORD size, LONGLONG at, LONGLONG lasts) {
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

    void picture(const BYTE *pixels, LONGLONG t) {
        frame = std::max(frame, t * fps / SECOND);  // a slow computer skips frames, the time stays right
        if (out) write(video, pixels, w * h * 4, frame * SECOND / fps, SECOND / fps);
        if (stream) stream->picture(pixels, frame * SECOND / fps);
        frame++;
        made++;
    }

    void samples(const std::vector<int> &sum) {
        std::vector<short> pcm(sum.size());
        for (size_t i = 0; i < pcm.size(); i++) pcm[i] = static_cast<short>(std::max(-32768, std::min(32767, sum[i])));
        LONGLONG n = static_cast<LONGLONG>(sum.size() / 2);
        if (out) write(audio, pcm.data(), static_cast<DWORD>(n * 4), sound * SECOND / RATE, n * SECOND / RATE);
        if (stream) stream->samples(pcm.data(), static_cast<size_t>(n), sound * SECOND / RATE);
        sound += n;
    }

    void finish() {
        if (stream) stream->finish();
        if (out) need(out->Finalize(), tr(L"The video could not be finished", L"Video tidak bisa diselesaikan"));
    }
};

// ---- Engine: one thread that draws the scenes all the time, for the preview and for the video -----------------------------

static wstring microphone_text(Mic m, const wstring &name) {
    switch (m) {
    case Mic::OFF: return L"";
    case Mic::WORKS: return tr(L"Microphone: ", L"Mikrofon: ") + name + tr(L"\nSay something: the green bar moves when it hears you.", L"\nCoba bicara: bilah hijau bergerak kalau suara Anda terdengar.");
    case Mic::DENIED: return tr(L"Windows blocks the microphone. Turn on \"Allow desktop apps to access your microphone\" in Settings, Privacy, Microphone.",
                                L"Windows memblokir mikrofon. Nyalakan \"Izinkan aplikasi desktop mengakses mikrofon\" di Pengaturan, Privasi, Mikrofon.");
    case Mic::MISSING: return tr(L"Windows has no microphone that is turned on. Look in Settings, System, Sound, Input.", L"Tidak ada mikrofon yang menyala di Windows. Lihat Pengaturan, Sistem, Suara, Input.");
    case Mic::MUTED: return tr(L"The microphone is muted in Windows. Turn it up in Settings, System, Sound, Input.", L"Mikrofon dibisukan di Windows. Naikkan volumenya di Pengaturan, Sistem, Suara, Input.");
    case Mic::SILENT: return tr(L"The microphone sends no sound at all. Look for a microphone key on the keyboard, or choose another microphone.",
                                L"Mikrofon tidak mengirim suara sama sekali. Cek tombol mikrofon di keyboard, atau pilih mikrofon lain.");
    case Mic::BROKEN: break;
    }
    return tr(L"The microphone could not be used. Is another program using it?", L"Mikrofon tidak bisa dipakai. Apakah sedang dipakai program lain?");
}

#include "viewer.h"

struct Engine {
    std::mutex lock;  // for the values up to the empty line
    std::vector<Scene> scenes{1};
    size_t current = 0;
    Options options;
    wstring file, shot, error, note;  // file: empty when a live stream is not saved
    live::Address address;
    std::string key;
    wstring live_reason;
    std::vector<BYTE> preview = std::vector<BYTE>(PREVIEW_W * PREVIEW_H * 4);

    std::atomic<bool> quit{false}, record{false}, recording{false}, pause{false}, show{true}, shot_done{false}, shot_ok{false}, no_camera{false};
    std::atomic<bool> writing{false};  // the encoder is ready, from here on everything is in the video
    std::atomic<bool> live{false};
    std::atomic<int> live_state{0};
    std::atomic<LONGLONG> length{0}, live_sent{0};
    std::atomic<int> computer_peak{0}, microphone_peak{0};
    std::vector<Box> boxes;  // of the preview
    SIZE shown{16, 9};  // the size of the video in the preview
    std::atomic<bool> moving{false};  // something is being moved with the mouse, so the preview has to be quick
    Viewer viewer;
    std::atomic<Mic> mic{Mic::OFF};
    wstring mic_name;
    HWND tell = nullptr;
    std::thread thread;

    void start(HWND window) {
        tell = window;
        thread = std::thread([this] {
            CoInitializeEx(nullptr, COINIT_MULTITHREADED);
            bool media = SUCCEEDED(MFStartup(MF_VERSION));
            loop(media);
            if (media) MFShutdown();
            CoUninitialize();
        });
    }
    void end() {
        quit = true;
        if (thread.joinable()) thread.join();
    }

    static SIZE target(const Scene &s, const Options &o, bool live) {
        SIZE z = size_of(s);
        if (o.size == 1080 || (live && !o.size && (z.cx > 1920 || z.cy > 1080))) return {1920, 1080};  // more is too much for the services
        if (o.size == 720) return {1280, 720};
        return {z.cx & ~1L, z.cy & ~1L};
    }

    std::atomic<int> made{0}, lost{0};  // pictures of the last video, for the tests

    // What the window shows about the live stream.
    void look(Stream &s) {
        int now = s.out.state;
        live_sent = s.out.sent.load();
        if (now == live_state) return;
        std::string why = s.out.reason();
        std::lock_guard<std::mutex> l(lock);
        live_reason.clear();
        for (char c : why) live_reason += static_cast<wchar_t>(static_cast<unsigned char>(c));
        live_state = now;
    }

    void loop(bool media) {
        Nap nap;
        std::unique_ptr<Canvas> canvas;
        std::unique_ptr<Writer> writer;
        std::unique_ptr<Input> computer, microphone;
        std::unique_ptr<Canvas> small;
        Camera camera;
        std::vector<int> sum;
        wstring asked_for;
        ULONGLONG try_microphone = 0;
        int since_preview = 0, since_view = 0;
        auto finished = [&](const wstring &problem) {
            wstring e = problem;
            if (writer) {
                if (writer->stream) writer->stream->finish(), look(*writer->stream);
                try {
                    writer->finish();
                } catch (const Failure &f) {
                    if (e.empty()) e = text(f);
                }
            }
            if (writer) made = writer->made, lost = writer->stream ? writer->stream->lost.load() : 0;
            writer.reset();
            writing = false;
            computer.reset();
            computer_peak = microphone_peak = 0;
            {
                std::lock_guard<std::mutex> l(lock);
                error = e;
            }
            record = pause = false;
            {
                std::lock_guard<std::mutex> l(lock);
                key.clear();
            }
            recording = false;
            if (tell) PostMessage(tell, WM_APP, 0, 0);
        };
        while (true) {
            if (quit) record = false;
            Scene scene;
            Options o;
            size_t count;
            bool gone;
            wstring to, picture_to;
            std::vector<wstring> pictures;
            {
                std::lock_guard<std::mutex> l(lock);
                gone = recording && !record && !writer;  // stopped before it could begin
                count = scenes.size();
                scene = scenes[std::min(current, count - 1)];
                o = options;
                to = file;
                picture_to = shot;
                shot.clear();
                if (record && !writer) for (auto &s : scenes) pictures.push_back(s.picture);
            }
            if (gone) finished(tr(L"The recording was too short", L"Rekamannya terlalu pendek"));
            bool working = record || writer || show || viewer.open() || !picture_to.empty();
            if (scene.camera && working && media) camera.start();
            else if (camera.thread.joinable()) camera.end();
            no_camera = scene.camera && camera.failed;

            // A chosen microphone is open while the window can be seen, so that its meter moves before the recording.
            // One that is lost comes back by itself.
            if (microphone && (!o.microphone || !working || (!writer && asked_for != o.microphone_id))) microphone.reset(), try_microphone = 0;
            Mic now = o.microphone && working ? mic.load() : Mic::OFF;
            if (o.microphone && working && !microphone && GetTickCount64() >= try_microphone) {
                microphone = std::make_unique<Input>();
                asked_for = o.microphone_id;
                now = microphone->open_microphone(asked_for, o.own_format);
                if (now == Mic::WORKS) {
                    std::lock_guard<std::mutex> l(lock);
                    mic_name = microphone->name;
                } else {
                    microphone.reset();
                }
                try_microphone = GetTickCount64() + 2000;
            }
            if (microphone) {
                if (microphone->read()) now = microphone->state();
                else microphone.reset(), now = Mic::BROKEN, microphone_peak = 0;
            } else {
                microphone_peak = 0;
            }
            if (mic.exchange(now) != now && tell) PostMessage(tell, WM_APP + 3, 0, 0);
            if (microphone && !writer) {
                sum.assign(microphone->waiting.size(), 0);
                microphone_peak = microphone->mix(sum, o.microphone_volume, o.gate);
            }

            LONGLONG next = SECOND / 5;
            try {
                SIZE z = writer ? SIZE{writer->w, writer->h} : target(scene, o, live);
                bool usable = z.cx >= 64 && z.cy >= 64 && z.cx <= 4096 && z.cy <= 2304;
                if (!usable && record)
                    throw Failure{z.cx > 4096 || z.cy > 2304 ? tr(L"This screen is larger than 4096 x 2304. Choose 1920 x 1080 below", L"Layar ini lebih besar dari 4096 x 2304. Pilih 1920 x 1080 di bawah")
                                                           : tr(L"The window is too small or closed", L"Jendelanya terlalu kecil atau sudah ditutup"), E_INVALIDARG};
                if (usable && (!canvas || canvas->w != z.cx || canvas->h != z.cy)) canvas.reset(), canvas = std::make_unique<Canvas>(z.cx, z.cy);
                if (record && !writer) {
                    if (!media) throw Failure{tr(L"Windows has no video support here (install the Media Feature Pack)", L"Windows ini tidak punya fitur video (pasang Media Feature Pack)"), E_FAIL};
                    for (auto &p : pictures) if (!p.empty() && Gdiplus::Image(p.c_str()).GetLastStatus() != Gdiplus::Ok)
                        throw Failure{tr(L"The picture cannot be opened", L"Gambar tidak bisa dibuka"), E_FAIL};
                    wstring n;
                    if (o.computer) {
                        computer = std::make_unique<Input>();
                        if (!computer->open_computer()) computer.reset(), n = tr(L"No computer sound was found.", L"Suara komputer tidak ditemukan.");
                    }
                    if (o.microphone && !microphone) n += wstring(n.empty() ? L"" : L" ") + microphone_text(now, L"");
                    {
                        std::lock_guard<std::mutex> l(lock);
                        note = n;
                    }
                    writer = std::make_unique<Writer>(to, z.cx, z.cy, o.fps, computer || o.microphone || live);
                    if (live) {
                        std::lock_guard<std::mutex> l(lock);
                        writer->stream = std::make_unique<Stream>(address, key, z.cx, z.cy, o.fps);
                        key.clear();
                    }
                    if (microphone) microphone->waiting.clear(), microphone->flowing = false;  // from before the start
                    writing = true;
                }
                if (writer && record && count == 1 && scene.window && !IsWindow(scene.window)) {
                    {
                        std::lock_guard<std::mutex> l(lock);
                        note = tr(L"The window was closed, so the recording ended.", L"Jendelanya ditutup, jadi rekaman berhenti.");
                    }
                    record = false;
                }
                if (writer && writer->stream) {
                    look(*writer->stream);
                    if (writer->stream->failed) {
                        std::lock_guard<std::mutex> l(lock);
                        live_reason = writer->stream->error;
                        live_state = live::FAILED;
                    }
                    if (live_state == live::FAILED) record = false;
                }
                if (writer && !record) {
                    finished(L"");
                    continue;
                }
                if (quit) break;
                if (canvas && usable && working) canvas->draw(scene, camera);
                else if (canvas) canvas->grabs.clear();
                if (canvas && usable && viewer.open()) {
                    if (!writer) next = SECOND / 30;
                    if (!writer || ++since_view >= writer->fps / 30) since_view = 0, viewer.give(canvas->pixels, canvas->w, canvas->h);
                }
                if (moving && !writer) next = SECOND / 30;
                if (writer) {
                    if (live) pause = false;  // viewers would only see a stream that hangs
                    writer->pause(pause);
                    LONGLONG t = writer->time();
                    if (!pause) writer->picture(canvas->pixels, t);
                    if (computer) computer->read();
                    LONGLONG n = (t - SECOND / 10) * RATE / SECOND - writer->sound;
                    if (pause) {
                        if (computer) computer->waiting.clear();
                        if (microphone) microphone->waiting.clear();
                    } else if ((computer || o.microphone || writer->stream) && n >= RATE / 100) {  // the services want a sound track, so a silent one if need be
                        sum.assign(n * 2, 0);
                        if (computer) computer_peak = computer->mix(sum, o.computer ? o.computer_volume : 0, false);
                        if (microphone) microphone_peak = microphone->mix(sum, o.microphone_volume, o.gate);
                        writer->samples(sum);
                    }
                    length = t;
                    next = pause ? SECOND / 20 : writer->frame * SECOND / writer->fps - writer->time();
                }
                if (canvas && usable && show && (!writer || ++since_preview >= writer->fps / (moving ? 15 : 5))) {
                    since_preview = 0;
                    if (!small) small = std::make_unique<Canvas>(PREVIEW_W, PREVIEW_H);
                    double k = std::min(static_cast<double>(PREVIEW_W) / z.cx, static_cast<double>(PREVIEW_H) / z.cy);
                    int pw = static_cast<int>(z.cx * k), ph = static_cast<int>(z.cy * k);
                    PatBlt(small->dc, 0, 0, PREVIEW_W, PREVIEW_H, BLACKNESS);
                    SetStretchBltMode(small->dc, writer ? COLORONCOLOR : HALFTONE);
                    StretchBlt(small->dc, (PREVIEW_W - pw) / 2, (PREVIEW_H - ph) / 2, pw, ph, canvas->dc, 0, 0, z.cx, z.cy, SRCCOPY);
                    GdiFlush();
                    {
                        std::lock_guard<std::mutex> l(lock);
                        memcpy(preview.data(), small->pixels, preview.size());
                        boxes = canvas->boxes;
                        shown = z;
                    }
                    if (tell) PostMessage(tell, WM_APP + 1, 0, 0);
                }
                if (!picture_to.empty()) {
                    shot_ok = canvas && usable && canvas->save(picture_to);
                    shot_done = true;
                    if (tell) PostMessage(tell, WM_APP + 2, 0, 0);
                }
            } catch (const Failure &f) {
                finished(text(f));
                if (!writer && !record) Sleep(100);
            }
            if (next > 0) nap.wait(next);
        }
    }

    static wstring text(const Failure &f) {
        wchar_t code[32];
        swprintf(code, 32, L" (0x%08lX)", static_cast<unsigned long>(f.code));
        return f.what + wstring(code);
    }
};

// ---- Window -----------------------------------------------------------------------------------------------------------

enum { SOURCE = 100, REFRESH, TEXT, PICTURE, NO_PICTURE, COMPUTER, MICROPHONE, RECORD, FOLDER, SCENES, ADD, REMOVE, CAMERA, GATE, COMPUTER_VOLUME,
       MICROPHONE_VOLUME, SIZES, SPEED, PAUSE, SHOT, PREVIEW,
       GO_LIVE, MICROPHONES, EXTRA, VIEWER, TEXT_SMALLER, TEXT_LARGER, SERVICE = 200, SERVER, KEY, FORGET, KEEP };
enum { KEY_RECORD = 1, KEY_PAUSE, KEY_SHOT, KEY_SCENE = 10 };
static const size_t MOST_SCENES = 6;
static const COLORREF BACK = RGB(5, 8, 22), CARD = RGB(17, 24, 39), CYAN = RGB(0, 229, 255), WHITE = RGB(248, 250, 252), GREY = RGB(148, 163, 184), RED = RGB(239, 68, 68), GREEN = RGB(34, 197, 94);

struct Source { wstring name; HWND window; RECT area; bool stage = false; };
static std::vector<Source> sources;
static Engine engine;
static HWND main_window, status_line, picture_line;
static HFONT font_text, font_big;
static HBRUSH brush_back, brush_card;
static wstring last_file;
static HWND live_window;  // the questions before a live stream, while they are open
struct LiveSettings {
    int service = 0;
    wstring server;
    bool keep = true;
};
static LiveSettings live_settings;
struct LiveService { const wchar_t *name, *store; const char *address; };
static const LiveService SERVICES[] = {{L"YouTube", L"NEX Studio/youtube", "rtmps://a.rtmps.youtube.com:443/live2"},
                                   {L"Twitch", L"NEX Studio/twitch", "rtmps://ingest.global-contribute.live-video.net:443/app"},
                                   {nullptr, L"NEX Studio/own", ""}};
static bool filling = false;  // while the program itself changes the fields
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

static wstring new_file(const wchar_t *end) {
    SYSTEMTIME t;
    GetLocalTime(&t);
    wchar_t name[80];
    swprintf(name, 80, L"\\NEX %04d-%02d-%02d %02d.%02d.%02d.%ls", t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute, t.wSecond, end);
    return videos_folder() + name;
}

static BOOL CALLBACK add_screen(HMONITOR m, HDC, LPRECT, LPARAM) {
    MONITORINFO i{};
    i.cbSize = sizeof i;
    GetMonitorInfo(m, &i);
    int n = static_cast<int>(sources.size()) + 1;
    wchar_t name[96];
    swprintf(name, 96, L"%ls %d (%ld x %ld)", tr(L"Whole screen", L"Seluruh layar"), n, i.rcMonitor.right - i.rcMonitor.left, i.rcMonitor.bottom - i.rcMonitor.top);
    sources.push_back({name, nullptr, i.rcMonitor, false});
    return TRUE;
}

// The name of the program a window belongs to, such as "Spotify"; empty when Windows does not tell.
static wstring app_of(HWND w) {
    static std::map<wstring, wstring> known;
    DWORD process = 0, size = MAX_PATH * 4;
    wchar_t path[MAX_PATH * 4];
    GetWindowThreadProcessId(w, &process);
    HANDLE p = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, process);
    bool ok = p && QueryFullProcessImageNameW(p, 0, path, &size);
    if (p) CloseHandle(p);
    if (!ok) return L"";
    auto there = known.find(path);
    if (there != known.end()) return there->second;
    wstring name = path, file = name.substr(name.rfind(L'\\') + 1);
    name = file.substr(0, file.rfind(L'.'));
    DWORD length = GetFileVersionInfoSizeW(path, nullptr);
    std::vector<BYTE> info(length);
    struct { WORD language, code; } *t = nullptr;
    UINT n = 0;
    if (length && GetFileVersionInfoW(path, 0, length, info.data()) && VerQueryValueW(info.data(), L"\\VarFileInfo\\Translation", reinterpret_cast<void **>(&t), &n) && n >= sizeof *t) {
        wchar_t key[80], *text = nullptr;
        swprintf(key, 80, L"\\StringFileInfo\\%04x%04x\\FileDescription", t->language, t->code);
        if (VerQueryValueW(info.data(), key, reinterpret_cast<void **>(&text), &n) && n > 1 && *text) name = wstring(text).substr(0, 40);
    }
    if (!_wcsicmp(file.c_str(), L"ApplicationFrameHost.exe")) name.clear();  // apps of the Store; their title is their name
    return known[path] = name;
}

static BOOL CALLBACK add_window(HWND w, LPARAM) {
    wchar_t title[200];
    DWORD hidden = 0;
    DwmGetWindowAttribute(w, DWMWA_CLOAKED, &hidden, sizeof hidden);
    if (w == main_window || w == engine.viewer.handle_of() || !IsWindowVisible(w) || hidden || GetWindow(w, GW_OWNER) || (GetWindowLongPtr(w, GWL_EXSTYLE) & WS_EX_TOOLWINDOW)) return TRUE;
    if (w == GetShellWindow() || !GetWindowText(w, title, 200)) return TRUE;
    wstring app = app_of(w), name = title, end = L" - " + app;
    if (!app.empty() && name.size() > end.size() && !name.compare(name.size() - end.size(), end.size(), end)) name.resize(name.size() - end.size());
    sources.push_back({app.empty() || app == name ? name : app + L": " + name, w, {}, false});
    return TRUE;
}

static void find_sources() {
    sources.clear();
    EnumDisplayMonitors(nullptr, nullptr, add_screen, 0);
    bool small = GetSystemMetrics(SM_CYSCREEN) < 1000;  // a laptop with a small screen is often not fast either
    sources.push_back({tr(L"Virtual screen (viewers do not see the computer)", L"Layar virtual (isi laptop tidak terlihat)"), nullptr, small ? RECT{0, 0, 1280, 720} : RECT{0, 0, 1920, 1080}, true});
    EnumWindows(add_window, 0);
}

static void say(const wstring &text) { SetWindowText(status_line, text.c_str()); }

static Scene scene_now() {
    std::lock_guard<std::mutex> l(engine.lock);
    return engine.scenes[engine.current];
}

template <class F> static void change_scene(F f) {
    std::lock_guard<std::mutex> l(engine.lock);
    f(engine.scenes[engine.current]);
}

static wstring settings_file() {
    PWSTR p = nullptr;
    wstring dir = SUCCEEDED(SHGetKnownFolderPath(FOLDERID_RoamingAppData, KF_FLAG_CREATE, nullptr, &p)) ? p : L".";
    CoTaskMemFree(p);
    dir += L"\\NEX Studio";
    CreateDirectoryW(dir.c_str(), nullptr);
    dir += L"\\settings.ini";
    if (GetFileAttributes(dir.c_str()) == INVALID_FILE_ATTRIBUTES)  // the mark at the start lets Windows keep all letters
        if (FILE *f = _wfopen(dir.c_str(), L"wb")) fwrite("\xFF\xFE", 1, 2, f), fclose(f);
    return dir;
}

static void save_settings() {
    wstring file = settings_file();
    std::lock_guard<std::mutex> l(engine.lock);
    auto put = [&](const wstring &part, const wchar_t *key, const wstring &v) { WritePrivateProfileString(part.c_str(), key, (L"\"" + v + L"\"").c_str(), file.c_str()); };
    const Options &o = engine.options;
    put(L"options", L"size", std::to_wstring(o.size));
    put(L"options", L"fps", std::to_wstring(o.fps));
    put(L"options", L"computer", std::to_wstring(o.computer));
    put(L"options", L"microphone", std::to_wstring(o.microphone));
    put(L"options", L"microphone_id", o.microphone_id);
    put(L"options", L"gate", std::to_wstring(o.gate));
    put(L"options", L"computer_volume", std::to_wstring(o.computer_volume));
    put(L"options", L"microphone_volume", std::to_wstring(o.microphone_volume));
    put(L"live", L"service", std::to_wstring(live_settings.service));
    put(L"live", L"server", live_settings.server);
    put(L"live", L"keep", std::to_wstring(live_settings.keep));
    put(L"options", L"scenes", std::to_wstring(engine.scenes.size()));
    for (size_t i = 0; i < engine.scenes.size(); i++) {
        const Scene &s = engine.scenes[i];
        wstring part = L"scene" + std::to_wstring(i + 1);
        put(part, L"source", s.source);
        put(part, L"text", s.text);
        put(part, L"picture", s.picture);
        put(part, L"camera", std::to_wstring(s.camera));
        auto place = [](const Place &p) {
            wchar_t v[100];
            swprintf(v, 100, L"%d %d %d", static_cast<int>(p.x * 10000), static_cast<int>(p.y * 10000), static_cast<int>(p.size * 10000));
            return wstring(v);
        };
        put(part, L"text_at", place(s.text_at));
        put(part, L"picture_at", place(s.picture_at));
        put(part, L"camera_at", place(s.camera_at));
        for (size_t k = 0; k < MOST_EXTRAS; k++) {
            bool there = k < s.extras.size();
            put(part, (L"window" + std::to_wstring(k + 1)).c_str(), there ? s.extras[k].name : L"");
            put(part, (L"window" + std::to_wstring(k + 1) + L"_at").c_str(), there ? place(s.extras[k].at) : L"");
        }
    }
}

static void load_settings() {
    wstring file = settings_file();
    auto get = [&](const wstring &part, const wchar_t *key) {
        wchar_t v[1200];
        GetPrivateProfileString(part.c_str(), key, L"", v, 1200, file.c_str());
        return wstring(v);
    };
    auto number = [&](const wchar_t *key, int standard, int least, int most) {
        return std::max(least, std::min(most, static_cast<int>(GetPrivateProfileInt(L"options", key, standard, file.c_str()))));
    };
    std::lock_guard<std::mutex> l(engine.lock);
    Options &o = engine.options;
    int size = number(L"size", 0, 0, 1080);
    o.size = size == 720 || size == 1080 ? size : 0;
    o.fps = number(L"fps", 30, 30, 60) > 30 ? 60 : 30;
    o.computer = number(L"computer", 1, 0, 1);
    o.microphone = number(L"microphone", 0, 0, 1);
    o.microphone_id = get(L"options", L"microphone_id");
    o.gate = number(L"gate", 1, 0, 1);
    o.computer_volume = number(L"computer_volume", 100, 0, 200);
    o.microphone_volume = number(L"microphone_volume", 100, 0, 200);
    live_settings.service = std::max(0, std::min(2, _wtoi(get(L"live", L"service").c_str())));
    live_settings.server = get(L"live", L"server");
    live_settings.keep = get(L"live", L"keep") != L"0";
    engine.scenes.assign(number(L"scenes", 1, 1, MOST_SCENES), Scene{});
    for (size_t i = 0; i < engine.scenes.size(); i++) {
        Scene &s = engine.scenes[i];
        wstring part = L"scene" + std::to_wstring(i + 1);
        s.source = get(part, L"source");
        s.text = get(part, L"text");
        s.picture = get(part, L"picture");
        s.camera = get(part, L"camera") == L"1";
        auto place = [&](const wstring &key) {
            int x = 0, y = 0, size = 0;
            if (swscanf(get(part, key.c_str()).c_str(), L"%d %d %d", &x, &y, &size) != 3 || size < 1 || size > 50000 || std::abs(x) > 50000 || std::abs(y) > 50000) return Place{};
            return Place{x / 10000., y / 10000., size / 10000.};
        };
        s.text_at = place(L"text_at");
        s.picture_at = place(L"picture_at");
        s.camera_at = place(L"camera_at");
        for (size_t k = 1; k <= MOST_EXTRAS; k++) {
            wstring key = L"window" + std::to_wstring(k);
            Extra e{nullptr, get(part, key.c_str()), place(key + L"_at")};
            if (!e.name.empty() && e.at.size > 0) s.extras.push_back(e);
        }
    }
}

// The source with this name, else another window of the same program, because titles change.
static const Source *find_source(const wstring &name, bool only_windows) {
    for (auto &x : sources) if (x.name == name && (x.window || !only_windows)) return &x;
    size_t n = name.find(L": ");
    if (n != wstring::npos) for (auto &x : sources) if (x.window && !x.name.compare(0, n + 2, name, 0, n + 2)) return &x;
    return nullptr;
}

// Gives every scene its screen or window again. A program that is gone leaves an empty virtual screen, never the whole
// screen: viewers must not suddenly see everything.
static void connect_scenes() {
    std::lock_guard<std::mutex> l(engine.lock);
    for (Scene &s : engine.scenes) {
        for (Extra &e : s.extras) {
            if (e.window && IsWindow(e.window)) continue;
            e.window = nullptr;
            if (const Source *x = find_source(e.name, true)) e.window = x->window;
        }
        if (s.window && IsWindow(s.window)) continue;
        const Source *found = find_source(s.source, false);
        if (!found && (s.source.empty() || !s.source.compare(0, 12, L"Whole screen") || !s.source.compare(0, 13, L"Seluruh layar"))) found = &sources[0];
        if (!found) {  // keeps the name, to find the program when it is open again
            for (auto &x : sources) if (x.stage) s.area = x.area;
            s.window = nullptr;
            s.stage = true;
            continue;
        }
        s.window = found->window;
        s.area = found->area;
        s.source = found->name;
        s.stage = found->stage;
    }
}

// Shows the values of the scene that is on.
static void fill() {
    filling = true;
    size_t count, now;
    {
        std::lock_guard<std::mutex> l(engine.lock);
        count = engine.scenes.size();
        now = engine.current;
    }
    SendMessage(item(SCENES), LB_RESETCONTENT, 0, 0);
    for (size_t i = 1; i <= count; i++) SendMessage(item(SCENES), LB_ADDSTRING, 0, reinterpret_cast<LPARAM>((tr(L"Scene ", L"Adegan ") + std::to_wstring(i)).c_str()));
    SendMessage(item(SCENES), LB_SETCURSEL, now, 0);
    Scene s = scene_now();
    SendMessage(item(SOURCE), CB_RESETCONTENT, 0, 0);
    int select = 0;
    for (size_t i = 0; i < sources.size(); i++) {
        SendMessage(item(SOURCE), CB_ADDSTRING, 0, reinterpret_cast<LPARAM>(sources[i].name.c_str()));
        if (s.window ? sources[i].window == s.window : s.stage ? sources[i].stage : !sources[i].window && sources[i].name == s.source) select = static_cast<int>(i);
    }
    SendMessage(item(SOURCE), CB_SETCURSEL, select, 0);
    SetWindowText(item(TEXT), s.text.c_str());
    SetWindowText(picture_line, s.picture.empty() ? tr(L"No picture", L"Tanpa gambar") : s.picture.substr(s.picture.rfind(L'\\') + 1).c_str());
    CheckDlgButton(main_window, CAMERA, s.camera ? BST_CHECKED : BST_UNCHECKED);
    filling = false;
}

static std::vector<MicrophoneDevice> known_microphones;

static void fill_microphones() {
    known_microphones = microphones();
    wstring id;
    {
        std::lock_guard<std::mutex> l(engine.lock);
        id = engine.options.microphone_id;
    }
    SendMessage(item(MICROPHONES), CB_RESETCONTENT, 0, 0);
    SendMessage(item(MICROPHONES), CB_ADDSTRING, 0, reinterpret_cast<LPARAM>(tr(L"Microphone that Windows prefers", L"Mikrofon pilihan Windows")));
    LRESULT chosen = 0;
    for (auto &m : known_microphones) {
        LRESULT i = SendMessage(item(MICROPHONES), CB_ADDSTRING, 0, reinterpret_cast<LPARAM>(m.name.c_str()));
        if (m.id == id) chosen = i;
    }
    SendMessage(item(MICROPHONES), CB_SETCURSEL, chosen, 0);
}

static void refresh() {
    if (!engine.recording) fill_microphones();
    find_sources();
    if (sources.empty()) return;
    connect_scenes();
    fill();
}

#include "arrange.h"

static void go_to(size_t scene) {
    picked = NOTHING;
    {
        std::lock_guard<std::mutex> l(engine.lock);
        if (scene >= engine.scenes.size()) return;
        engine.current = scene;
    }
    fill();
}

static void show_state() {
    bool on = engine.record || engine.recording;
    for (int id : {SIZES, SPEED, COMPUTER, MICROPHONE, MICROPHONES}) EnableWindow(item(id), !on);
    EnableWindow(item(GO_LIVE), !on);
    EnableWindow(item(PAUSE), on && !engine.live);
    InvalidateRect(item(RECORD), nullptr, TRUE);
    InvalidateRect(item(PAUSE), nullptr, TRUE);
}

static void begin(bool live, const live::Address &address, const std::string &key) {
    {
        std::lock_guard<std::mutex> l(engine.lock);
        engine.file = last_file = !live || live_settings.keep ? new_file(L"mp4") : L"";
        engine.live = live;
        engine.address = address;
        engine.key = key;
        engine.live_reason.clear();
        engine.live_state = live::CONNECTING;
        engine.live_sent = 0;
        engine.error.clear();
        engine.note.clear();
        engine.length = 0;
        engine.pause = false;
        engine.recording = engine.record = true;
    }
    SetTimer(main_window, 1, 250, nullptr);
    show_state();
}

static void toggle() {
    if (live_window) return;
    if (!engine.recording) return begin(false, {}, "");
    engine.record = false;
    say(engine.live ? tr(L"Ending the live stream...", L"Mengakhiri siaran...") : tr(L"Saving the video...", L"Menyimpan video..."));
}

static void toggle_pause() {
    if (!engine.recording || engine.live) return;
    engine.pause = !engine.pause;
    InvalidateRect(item(PAUSE), nullptr, TRUE);
}

static void take_shot() {
    std::lock_guard<std::mutex> l(engine.lock);
    engine.shot = new_file(L"png");
}

static void ended() {
    KillTimer(main_window, 1);
    wstring error, note;
    {
        std::lock_guard<std::mutex> l(engine.lock);
        error = engine.error;
        note = engine.note;
    }
    wstring saved = last_file.empty() ? L"" : tr(L"Saved: ", L"Tersimpan: ") + last_file.substr(last_file.rfind(L'\\') + 1);
    if (!error.empty()) {
        say(error);
        if (!last_file.empty()) DeleteFile(last_file.c_str());  // only the unusable file of this recording
    } else if (engine.live) {
        std::lock_guard<std::mutex> l(engine.lock);
        wstring end = engine.live_state == live::FAILED ? tr(L"The live stream ended: ", L"Siaran berhenti: ") + engine.live_reason : tr(L"The live stream has ended.", L"Siaran selesai.");
        say(end + (saved.empty() ? L"" : L"\n" + saved));
    } else {
        say(saved + (note.empty() ? L"" : L"\n" + note));
    }
    show_state();
    InvalidateRect(item(PREVIEW), nullptr, FALSE);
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
    change_scene([&](Scene &s) { s.picture = file; });
    fill();
}

static HWND add_to(HWND parent, const wchar_t *kind, const wchar_t *text, DWORD style, int id, int x, int y, int w, int h) {
    HWND c = CreateWindowEx(0, kind, text, WS_CHILD | WS_VISIBLE | style, px(x), px(y), px(w), px(h), parent, reinterpret_cast<HMENU>(static_cast<INT_PTR>(id)), GetModuleHandle(nullptr), nullptr);
    SendMessage(c, WM_SETFONT, reinterpret_cast<WPARAM>(font_text), TRUE);
    return c;
}

static HWND add(const wchar_t *kind, const wchar_t *text, DWORD style, int id, int x, int y, int w, int h) { return add_to(main_window, kind, text, style, id, x, y, w, h); }

static void add_slider(int id, int x, int y, int w, int value) {
    HWND c = add(TRACKBAR_CLASS, L"", WS_TABSTOP | TBS_HORZ | TBS_NOTICKS, id, x, y, w, 24);
    SendMessage(c, TBM_SETRANGE, TRUE, MAKELPARAM(0, 200));
    SendMessage(c, TBM_SETPAGESIZE, 0, 10);
    SendMessage(c, TBM_SETPOS, TRUE, value);
}

static const int METER_X = 516, METER_W = 340, METER_Y[2] = {328, 372};

static void build() {
    const DWORD tab = WS_TABSTOP, button = WS_TABSTOP | BS_OWNERDRAW, box = WS_TABSTOP | BS_AUTOCHECKBOX, list = WS_TABSTOP | CBS_DROPDOWNLIST | WS_VSCROLL;
    const Options o = engine.options;
    // Left: what the video shows, the scenes and the big button.
    SetWindowSubclass(add(L"STATIC", L"", SS_OWNERDRAW | WS_TABSTOP, PREVIEW, 20, 20, 472, 266), handle_preview, 1, 0);
    add(L"STATIC", tr(L"Scenes (click to switch, also while recording)", L"Adegan (klik untuk ganti, bisa saat merekam)"), 0, 0, 20, 298, 330, 20);
    add(L"LISTBOX", L"", tab | LBS_NOTIFY | WS_BORDER | WS_VSCROLL, SCENES, 20, 320, 340, 112);
    add(L"BUTTON", tr(L"Add", L"Tambah"), button, ADD, 372, 320, 120, 30);
    add(L"BUTTON", tr(L"Remove", L"Hapus"), button, REMOVE, 372, 358, 120, 30);
    add(L"BUTTON", tr(L"Viewer screen", L"Layar penonton"), button, VIEWER, 372, 402, 120, 30);
    SendMessage(add(L"BUTTON", L"", button, RECORD, 20, 446, 240, 52), WM_SETFONT, reinterpret_cast<WPARAM>(font_big), TRUE);
    add(L"BUTTON", L"", button, PAUSE, 272, 446, 104, 52);
    add(L"BUTTON", tr(L"Screenshot", L"Tangkap"), button, SHOT, 388, 446, 104, 52);
    // Right: the scene, the sound and the quality.
    add(L"STATIC", tr(L"This scene shows", L"Adegan ini menampilkan"), 0, 0, 516, 20, 250, 20);
    add(L"COMBOBOX", L"", list, SOURCE, 516, 42, 246, 320);
    SendMessage(item(SOURCE), CB_SETDROPPEDWIDTH, px(340), 0);
    add(L"BUTTON", tr(L"Refresh", L"Segarkan"), button, REFRESH, 772, 41, 84, 28);
    add(L"STATIC", tr(L"Text (optional)", L"Teks (boleh kosong)"), 0, 0, 516, 82, 300, 20);
    SendMessage(add(L"EDIT", L"", tab | WS_BORDER | ES_AUTOHSCROLL, TEXT, 516, 104, 252, 26), EM_LIMITTEXT, 200, 0);
    add(L"BUTTON", L"A-", button, TEXT_SMALLER, 776, 102, 36, 30);
    add(L"BUTTON", L"A+", button, TEXT_LARGER, 820, 102, 36, 30);
    add(L"BUTTON", tr(L"Add picture", L"Tambah gambar"), button, PICTURE, 516, 144, 120, 30);
    add(L"BUTTON", tr(L"Remove", L"Hapus"), button, NO_PICTURE, 646, 144, 70, 30);
    picture_line = add(L"STATIC", L"", SS_ENDELLIPSIS, 0, 726, 150, 130, 20);
    add(L"BUTTON", tr(L"Show my webcam", L"Tampilkan webcam"), box, CAMERA, 516, 186, 170, 24);
    add(L"BUTTON", tr(L"Add window ...", L"Tambah jendela ..."), button, EXTRA, 696, 184, 160, 30);
    add(L"STATIC", tr(L"Size", L"Ukuran"), 0, 0, 516, 228, 160, 20);
    add(L"COMBOBOX", L"", list, SIZES, 516, 250, 190, 200);
    add(L"STATIC", tr(L"Pictures per second", L"Gambar per detik"), 0, 0, 722, 228, 134, 20);
    add(L"COMBOBOX", L"", list, SPEED, 722, 250, 134, 200);
    for (const wchar_t *t : {tr(L"Like the source", L"Sama dengan sumber"), L"1920 x 1080", L"1280 x 720"}) SendMessage(item(SIZES), CB_ADDSTRING, 0, reinterpret_cast<LPARAM>(t));
    for (const wchar_t *t : {L"30", L"60"}) SendMessage(item(SPEED), CB_ADDSTRING, 0, reinterpret_cast<LPARAM>(t));
    SendMessage(item(SIZES), CB_SETCURSEL, o.size == 1080 ? 1 : o.size == 720 ? 2 : 0, 0);
    SendMessage(item(SPEED), CB_SETCURSEL, o.fps > 30, 0);
    add(L"BUTTON", tr(L"Computer", L"Komputer"), box, COMPUTER, 516, 300, 110, 24);
    add_slider(COMPUTER_VOLUME, 630, 300, 226, o.computer_volume);
    add(L"BUTTON", tr(L"Microphone", L"Mikrofon"), box, MICROPHONE, 516, 344, 110, 24);
    add_slider(MICROPHONE_VOLUME, 630, 344, 226, o.microphone_volume);
    add(L"COMBOBOX", L"", list, MICROPHONES, 516, 390, 340, 200);
    add(L"BUTTON", tr(L"Clear voice: less noise, louder if quiet", L"Perjelas suara: kurangi bising, keraskan"), box, GATE, 516, 428, 340, 24);
    add(L"BUTTON", tr(L"Go live ...", L"Siaran langsung ..."), button, GO_LIVE, 516, 470, 204, 28);
    add(L"BUTTON", tr(L"Open folder", L"Buka folder"), button, FOLDER, 736, 470, 120, 28);
    // The classic look of the boxes takes the colours of the window.
    for (int id : {COMPUTER, MICROPHONE, CAMERA, GATE}) SetWindowTheme(item(id), L"", L"");
    CheckDlgButton(main_window, COMPUTER, o.computer);
    CheckDlgButton(main_window, MICROPHONE, o.microphone);
    CheckDlgButton(main_window, GATE, o.gate);
    status_line = add(L"STATIC", tr(L"Ready. From any program: Ctrl+Shift+F9 records, F10 pauses, F8 takes a screenshot, 1 to 6 switch the scene.\nText, pictures and windows can be moved in the preview.",
                                    L"Siap. Dari program mana pun: Ctrl+Shift+F9 rekam, F10 jeda, F8 tangkap layar, 1 sampai 6 ganti adegan.\nTeks, gambar, dan jendela bisa digeser langsung di pratinjau."), 0, 0, 20, 512, 836, 40);
    refresh();
    show_state();
}

static void read_options() {
    auto on = [](int id) { return IsDlgButtonChecked(main_window, id) == BST_CHECKED; };
    LRESULT size = SendMessage(item(SIZES), CB_GETCURSEL, 0, 0);
    std::lock_guard<std::mutex> l(engine.lock);
    Options &o = engine.options;
    o.size = size == 1 ? 1080 : size == 2 ? 720 : 0;
    o.fps = SendMessage(item(SPEED), CB_GETCURSEL, 0, 0) == 1 ? 60 : 30;
    o.computer = on(COMPUTER);
    o.microphone = on(MICROPHONE);
    o.gate = on(GATE);
    o.computer_volume = static_cast<int>(SendMessage(item(COMPUTER_VOLUME), TBM_GETPOS, 0, 0));
    o.microphone_volume = static_cast<int>(SendMessage(item(MICROPHONE_VOLUME), TBM_GETPOS, 0, 0));
}

static void paint_button(const DRAWITEMSTRUCT *d) {
    if (d->CtlID == PREVIEW) {
        BITMAPINFO b{};
        b.bmiHeader = {sizeof(BITMAPINFOHEADER), PREVIEW_W, -PREVIEW_H, 1, 32, BI_RGB, 0, 0, 0, 0, 0};
        {
            std::lock_guard<std::mutex> l(engine.lock);
            SetStretchBltMode(d->hDC, COLORONCOLOR);
            StretchDIBits(d->hDC, 0, 0, d->rcItem.right, d->rcItem.bottom, 0, 0, PREVIEW_W, PREVIEW_H, engine.preview.data(), &b, DIB_RGB_COLORS, SRCCOPY);
        }
        paint_picked(d->hDC, d->hwndItem);
        return;
    }
    bool record = d->CtlID == RECORD || d->CtlID == IDOK, on = engine.recording, off = d->itemState & ODS_DISABLED;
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
    wstring label = d->CtlID == RECORD ? (on ? engine.live ? tr(L"End live stream  (Ctrl+R)", L"Akhiri siaran  (Ctrl+R)") : tr(L"Stop  (Ctrl+R)", L"Berhenti  (Ctrl+R)") : tr(L"Record  (Ctrl+R)", L"Rekam  (Ctrl+R)"))
                  : d->CtlID == PAUSE ? (engine.pause ? tr(L"Continue", L"Lanjut") : tr(L"Pause", L"Jeda")) : text;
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

// How loud each input is: green, and red when it is too loud.
static void paint_meters(HDC dc) {
    int peaks[2] = {engine.computer_peak, engine.microphone_peak};
    for (int i = 0; i < 2; i++) {
        double db = peaks[i] > 0 ? 20 * std::log10(peaks[i] / 32768.) : -60;
        int w = static_cast<int>(METER_W * std::max(0., std::min(1., (db + 60) / 60)));
        RECT all{px(METER_X), px(METER_Y[i]), px(METER_X + METER_W), px(METER_Y[i] + 8)}, part = all;
        part.right = px(METER_X + w);
        FillRect(dc, &all, brush_card);
        HBRUSH b = CreateSolidBrush(db > -3 ? RED : GREEN);
        FillRect(dc, &part, b);
        DeleteObject(b);
    }
}

// ---- Live: the questions before it, and the key ------------------------------------------------------------------------------

// The key of a service, encrypted by Windows for this user (Credential Manager). It is never shown again.
static std::string stored_key(int service) {
    CREDENTIALW *c = nullptr;
    if (!CredReadW(SERVICES[service].store, CRED_TYPE_GENERIC, 0, &c)) return "";
    std::string k(reinterpret_cast<char *>(c->CredentialBlob), c->CredentialBlobSize);
    CredFree(c);
    return k;
}
static bool store_key(int service, std::string key) {
    CREDENTIALW c{};
    wstring name = SERVICES[service].store, who = L"stream key";
    c.Type = CRED_TYPE_GENERIC;
    c.TargetName = &name[0];
    c.UserName = &who[0];
    c.Persist = CRED_PERSIST_LOCAL_MACHINE;
    c.CredentialBlobSize = static_cast<DWORD>(key.size());
    c.CredentialBlob = reinterpret_cast<BYTE *>(&key[0]);
    return CredWriteW(&c, 0);
}

static std::string plain(const wstring &w) {
    std::string s;
    for (wchar_t c : w) if (c > 32 && c < 127) s += static_cast<char>(c);  // keys and addresses have no other letters
    return s;
}
static wstring field_text(HWND parent, int id) {
    wchar_t t[400];
    GetDlgItemText(parent, id, t, 400);
    return t;
}

static void show_live() {
    int s = live_settings.service;
    bool has = !stored_key(s).empty();
    EnableWindow(GetDlgItem(live_window, SERVER), s == 2);
    SetWindowText(GetDlgItem(live_window, SERVER), s == 2 ? live_settings.server.c_str() : wstring(SERVICES[s].address, SERVICES[s].address + strlen(SERVICES[s].address)).c_str());
    SetWindowText(GetDlgItem(live_window, KEY), L"");
    SendMessage(GetDlgItem(live_window, KEY), EM_SETCUEBANNER, TRUE, reinterpret_cast<LPARAM>(has ? tr(L"Saved. Type here to replace it", L"Tersimpan. Ketik di sini untuk mengganti") : tr(L"Paste the key here", L"Tempel kuncinya di sini")));
    EnableWindow(GetDlgItem(live_window, FORGET), has);
    InvalidateRect(GetDlgItem(live_window, FORGET), nullptr, TRUE);
}

// Nothing goes to the internet before the last question is answered with yes.
static void ask_live() {
    int s = live_settings.service;
    live::Address to;
    auto tell = [](const wchar_t *text) { MessageBox(live_window, text, L"NEX Studio", MB_OK | MB_ICONINFORMATION); };
    if (!to.read(s == 2 ? plain(live_settings.server) : SERVICES[s].address)) return tell(tr(L"The address must look like rtmps://server/app", L"Alamatnya harus seperti rtmps://server/app"));
    std::string key = plain(field_text(live_window, KEY));
    if (!key.empty()) {
        if (!store_key(s, key)) return tell(tr(L"Windows could not store the key.", L"Windows tidak bisa menyimpan kuncinya."));
        show_live();
    }
    key = stored_key(s);
    if (key.empty()) return tell(tr(L"Enter the stream key first.", L"Isi dulu kunci siarannya."));
    int height;
    {
        std::lock_guard<std::mutex> l(engine.lock);
        height = Engine::target(engine.scenes[engine.current], engine.options, true).cy;
    }
    wstring host(to.host.begin(), to.host.end());
    wstring q = tr(L"Go live on ", L"Mulai siaran di ") + (s == 2 ? host : wstring(SERVICES[s].name)) + tr(L" now?\n\nViewers see and hear everything that your scenes show, also messages and passwords on the screen. It uses about ",
        L" sekarang?\n\nPenonton melihat dan mendengar semua yang ditampilkan adeganmu, termasuk pesan dan kata sandi di layar. Siaran memakai kuota sekitar ")
        + std::to_wstring(Stream::bits(height, engine.options.fps) / 1000 * 60 / 8000 + 1) + tr(L" MB per minute.", L" MB per menit.");
    if (!to.secure) q += tr(L"\n\nThis address is not encrypted (rtmp, not rtmps), so others in the network could read your key.",
                            L"\n\nAlamat ini tidak terenkripsi (rtmp, bukan rtmps), jadi orang lain di jaringan bisa membaca kuncimu.");
    if (MessageBox(live_window, q.c_str(), L"NEX Studio", MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2) != IDYES) return;
    SendMessage(live_window, WM_CLOSE, 0, 0);
    begin(true, to, key);
}

static void live_command(int id, int what) {
    switch (id) {
    case IDOK: ask_live(); break;
    case IDCANCEL: SendMessage(live_window, WM_CLOSE, 0, 0); break;
    case SERVICE:
        if (what != CBN_SELCHANGE) break;
        live_settings.service = std::max(0, std::min(2, static_cast<int>(SendMessage(GetDlgItem(live_window, SERVICE), CB_GETCURSEL, 0, 0))));
        show_live();
        break;
    case SERVER:
        if (what == EN_CHANGE && live_settings.service == 2) live_settings.server = field_text(live_window, SERVER);
        break;
    case KEEP: live_settings.keep = IsDlgButtonChecked(live_window, KEEP) == BST_CHECKED; break;
    case FORGET:
        CredDeleteW(SERVICES[live_settings.service].store, CRED_TYPE_GENERIC, 0);
        show_live();
        break;
    }
}

static void open_live() {
    if (live_window || engine.recording) return;
    RECT m, r{0, 0, px(480), px(400)};
    const DWORD style = WS_POPUP | WS_CAPTION | WS_SYSMENU;
    AdjustWindowRectExForDpi(&r, style, FALSE, 0, dpi);
    GetWindowRect(main_window, &m);
    live_window = CreateWindowEx(WS_EX_DLGMODALFRAME, L"NexStudioLive", tr(L"Live streaming", L"Siaran langsung"), style | WS_CLIPCHILDREN, m.left + px(190), m.top + px(80), r.right - r.left, r.bottom - r.top, main_window, nullptr, GetModuleHandle(nullptr), nullptr);
    if (!live_window) return;
    const DWORD tab = WS_TABSTOP, button = WS_TABSTOP | BS_OWNERDRAW;
    auto put = [](const wchar_t *kind, const wchar_t *text, DWORD style, int id, int x, int y, int w, int h) { return add_to(live_window, kind, text, style, id, x, y, w, h); };
    put(L"STATIC", tr(L"Where", L"Di mana"), 0, 0, 20, 18, 200, 20);
    HWND list = put(L"COMBOBOX", L"", tab | CBS_DROPDOWNLIST, SERVICE, 20, 40, 440, 200);
    for (auto &s : SERVICES) SendMessage(list, CB_ADDSTRING, 0, reinterpret_cast<LPARAM>(s.name ? s.name : tr(L"Own server", L"Server lain")));
    SendMessage(list, CB_SETCURSEL, live_settings.service, 0);
    put(L"STATIC", tr(L"Address", L"Alamat"), 0, 0, 20, 80, 200, 20);
    SendMessage(put(L"EDIT", L"", tab | WS_BORDER | ES_AUTOHSCROLL, SERVER, 20, 102, 440, 26), EM_LIMITTEXT, 300, 0);
    put(L"STATIC", tr(L"Stream key", L"Kunci siaran (stream key)"), 0, 0, 20, 140, 300, 20);
    SendMessage(put(L"EDIT", L"", tab | WS_BORDER | ES_AUTOHSCROLL | ES_PASSWORD, KEY, 20, 162, 330, 26), EM_LIMITTEXT, 300, 0);
    put(L"BUTTON", tr(L"Forget", L"Lupakan"), button, FORGET, 360, 161, 100, 28);
    put(L"STATIC", tr(L"YouTube Studio: Create > Go live > Stream. Twitch: Creator Dashboard > Settings > Stream. Whoever has the key can stream on your channel, so keep it secret. Windows stores it encrypted.",
                      L"YouTube Studio: Buat > Live streaming > Streaming. Twitch: Creator Dashboard > Settings > Stream. Siapa pun yang punya kunci ini bisa siaran di channel-mu, jadi rahasiakan. Windows menyimpannya terenkripsi."), 0, 0, 20, 200, 440, 78);
    SetWindowTheme(put(L"BUTTON", tr(L"Also save the video on this computer", L"Simpan juga videonya di komputer ini"), tab | BS_AUTOCHECKBOX, KEEP, 20, 290, 440, 24), L"", L"");
    CheckDlgButton(live_window, KEEP, live_settings.keep);
    SendMessage(put(L"BUTTON", tr(L"Go live", L"Mulai siaran"), button, IDOK, 20, 334, 280, 46), WM_SETFONT, reinterpret_cast<WPARAM>(font_big), TRUE);
    put(L"BUTTON", tr(L"Cancel", L"Batal"), button, IDCANCEL, 312, 334, 148, 46);
    show_live();
    EnableWindow(main_window, FALSE);
    ShowWindow(live_window, SW_SHOW);
    SetFocus(list);
}

static bool offer_settings = false;  // the user has just turned the microphone on

static void microphone_state() {
    Mic m = engine.mic;
    if (m == Mic::OFF || engine.recording) return;
    wstring name;
    {
        std::lock_guard<std::mutex> l(engine.lock);
        name = engine.mic_name;
    }
    say(microphone_text(m, name));
    bool ask = offer_settings && (m == Mic::DENIED || m == Mic::MISSING || m == Mic::MUTED);
    offer_settings = false;
    if (ask && MessageBox(main_window, (microphone_text(m, name) + tr(L"\n\nOpen the settings now?", L"\n\nBuka pengaturannya sekarang?")).c_str(), L"NEX Studio", MB_YESNO | MB_ICONINFORMATION) == IDYES)
        ShellExecute(main_window, L"open", m == Mic::DENIED ? L"ms-settings:privacy-microphone" : L"ms-settings:sound", nullptr, nullptr, SW_SHOWNORMAL);
}

static void command(int id, int what) {
    if (filling) return;
    switch (id) {
    case RECORD: toggle(); break;
    case PAUSE: toggle_pause(); break;
    case SHOT: take_shot(); break;
    case GO_LIVE: open_live(); break;
    case REFRESH: refresh(); break;
    case EXTRA: choose_extra(); break;
    case VIEWER:
        engine.viewer.show(main_window);
        if (!engine.recording) say(tr(L"The viewer screen shows only the finished picture. Share this window in a meeting, or double-click it on a projector to fill the screen.",
                                      L"Layar penonton hanya berisi hasil akhir. Bagikan jendela itu saat rapat, atau klik dua kali di proyektor supaya penuh layar."));
        break;
    case TEXT_SMALLER: case TEXT_LARGER:
        nudge(WORDS, 0, 0, id == TEXT_LARGER ? 1.15 : 1 / 1.15);
        picked = WORDS;
        break;
    case PICTURE: choose_picture(); break;
    case NO_PICTURE:
        change_scene([](Scene &s) { s.picture.clear(); });
        fill();
        break;
    case FOLDER: ShellExecute(main_window, L"open", videos_folder().c_str(), nullptr, nullptr, SW_SHOWNORMAL); break;
    case CAMERA: change_scene([](Scene &s) { s.camera = IsDlgButtonChecked(main_window, CAMERA) == BST_CHECKED; }); break;
    case TEXT:
        if (what == EN_CHANGE) {
            wchar_t text[300];
            GetDlgItemText(main_window, TEXT, text, 300);
            change_scene([&](Scene &s) { s.text = text; });
        }
        break;
    case SOURCE:
        if (what == CBN_DROPDOWN) refresh();  // programs that were opened since
        if (what == CBN_SELCHANGE) {
            LRESULT i = SendMessage(item(SOURCE), CB_GETCURSEL, 0, 0);
            if (i >= 0 && i < static_cast<LRESULT>(sources.size()))
                change_scene([&](Scene &s) { s.window = sources[i].window, s.area = sources[i].area, s.source = sources[i].name, s.stage = sources[i].stage; });
            if (i >= 0 && i < static_cast<LRESULT>(sources.size()) && sources[i].stage && !engine.recording)
                say(tr(L"Viewers see only what you put here. Click \"Add window ...\" and choose a program, such as your game, video or slides.",
                       L"Penonton hanya melihat yang Anda taruh di sini. Klik \"Tambah jendela ...\" lalu pilih program, misalnya game, video, atau presentasi."));
        }
        break;
    case SCENES:
        if (what == LBN_SELCHANGE) go_to(SendMessage(item(SCENES), LB_GETCURSEL, 0, 0));
        break;
    case ADD:
        {
            std::lock_guard<std::mutex> l(engine.lock);
            if (engine.scenes.size() >= MOST_SCENES) break;
            Scene s = engine.scenes[engine.current];  // most scenes differ in one thing only
            engine.scenes.push_back(s);
            engine.current = engine.scenes.size() - 1;
        }
        fill();
        break;
    case REMOVE:
        {
            std::lock_guard<std::mutex> l(engine.lock);
            if (engine.scenes.size() < 2) break;
            engine.scenes.erase(engine.scenes.begin() + static_cast<std::ptrdiff_t>(engine.current));
            engine.current = std::min(engine.current, engine.scenes.size() - 1);
        }
        fill();
        break;
    case MICROPHONE:
        offer_settings = IsDlgButtonChecked(main_window, MICROPHONE) == BST_CHECKED;
        if (!offer_settings) say(L"");
        read_options();
        break;
    case MICROPHONES:
        if (what == CBN_DROPDOWN) fill_microphones();  // one that was just plugged in
        if (what == CBN_SELCHANGE) {
            LRESULT i = SendMessage(item(MICROPHONES), CB_GETCURSEL, 0, 0);
            {
                std::lock_guard<std::mutex> l(engine.lock);
                engine.options.microphone_id = i > 0 && i <= static_cast<LRESULT>(known_microphones.size()) ? known_microphones[i - 1].id : L"";
            }
            CheckDlgButton(main_window, MICROPHONE, BST_CHECKED);
            read_options();
            microphone_state();
        }
        break;
    case COMPUTER: case GATE: read_options(); break;
    case SIZES: case SPEED:
        if (what == CBN_SELCHANGE) read_options();
        break;
    }
}

static LRESULT colours(UINT m, WPARAM a) {
    bool flat = m == WM_CTLCOLORSTATIC || m == WM_CTLCOLORBTN;
    SetTextColor(reinterpret_cast<HDC>(a), WHITE);
    SetBkColor(reinterpret_cast<HDC>(a), flat ? BACK : CARD);
    return reinterpret_cast<LRESULT>(flat ? brush_back : brush_card);
}

static LRESULT CALLBACK handle_live(HWND w, UINT m, WPARAM a, LPARAM b) {
    switch (m) {
    case WM_COMMAND: live_command(LOWORD(a), HIWORD(a)); return 0;
    case WM_DRAWITEM: paint_button(reinterpret_cast<const DRAWITEMSTRUCT *>(b)); return TRUE;
    case WM_CTLCOLORSTATIC: case WM_CTLCOLORBTN: case WM_CTLCOLOREDIT: case WM_CTLCOLORLISTBOX: return colours(m, a);
    case WM_CLOSE:
        EnableWindow(main_window, TRUE);  // first, or Windows brings another program to the front
        live_window = nullptr;
        DestroyWindow(w);
        SetForegroundWindow(main_window);
        return 0;
    }
    return DefWindowProc(w, m, a, b);
}

// "LIVE 00:01:23   4.5 Mbit/s"
static wstring live_text(const wstring &time) {
    static LONGLONG before = 0;
    static ULONGLONG at = 0;
    static double rate = 0;
    int state = engine.live_state;
    ULONGLONG now = GetTickCount64();
    LONGLONG sent = engine.live_sent;
    if (now - at > 2000) {
        rate = at && sent >= before ? static_cast<double>(sent - before) * 8 / 1000 / static_cast<double>(now - at) : 0;
        before = sent;
        at = now;
    }
    if (state == live::CONNECTING) return tr(L"Connecting to the server...", L"Menghubungi server...");
    std::lock_guard<std::mutex> l(engine.lock);
    if (state != live::ON) return tr(L"The connection was lost, trying again... ", L"Koneksi putus, mencoba lagi... ") + engine.live_reason;
    wchar_t text[120];
    swprintf(text, 120, L"%ls %ls   %.1f Mbit/s", tr(L"LIVE", L"SIARAN"), time.c_str(), rate);
    return text;
}

static LRESULT CALLBACK handle(HWND w, UINT m, WPARAM a, LPARAM b) {
    switch (m) {
    case WM_CREATE: {
        main_window = w;
        load_settings();
        build();
        const UINT keys = MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT;
        RegisterHotKey(w, KEY_RECORD, keys, VK_F9);
        RegisterHotKey(w, KEY_PAUSE, keys, VK_F10);
        RegisterHotKey(w, KEY_SHOT, keys, VK_F8);
        for (UINT i = 0; i < MOST_SCENES; i++) RegisterHotKey(w, KEY_SCENE + i, keys, '1' + i);
        engine.start(w);
        return 0;
    }
    case WM_HOTKEY:
        if (a == KEY_RECORD) toggle();
        else if (a == KEY_PAUSE) toggle_pause();
        else if (a == KEY_SHOT) take_shot();
        else go_to(a - KEY_SCENE);
        return 0;
    case WM_COMMAND: command(LOWORD(a), HIWORD(a)); return 0;
    case WM_HSCROLL: read_options(); return 0;
    case WM_SIZE: engine.show = a != SIZE_MINIMIZED; return 0;
    case WM_TIMER:
        if (engine.recording && engine.record && !engine.writing) {
            say(engine.live ? tr(L"Getting ready ...", L"Menyiapkan ...") : tr(L"Getting ready, not recording yet ...", L"Menyiapkan, belum merekam ..."));
        } else if (engine.recording && engine.record) {
            int s = static_cast<int>(engine.length / SECOND);
            wchar_t time[40];
            swprintf(time, 40, L"%02d:%02d:%02d", s / 3600, s / 60 % 60, s % 60);
            say((engine.live ? live_text(time) : (engine.pause ? tr(L"Paused ", L"Dijeda ") : tr(L"Recording ", L"Merekam ")) + wstring(time))
                + (engine.mic == Mic::OFF || engine.mic == Mic::WORKS ? L"" : L"\n" + microphone_text(engine.mic, L""))
                + (engine.no_camera ? tr(L"\nThe webcam cannot be used.", L"\nWebcam tidak bisa dipakai.") : L""));
        }
        return 0;
    case WM_APP: ended(); return 0;
    case WM_APP + 1: {
        InvalidateRect(item(PREVIEW), nullptr, FALSE);
        HDC dc = GetDC(w);
        paint_meters(dc);
        ReleaseDC(w, dc);
        if (engine.no_camera && !engine.recording) say(tr(L"The webcam cannot be used. Is another program using it?", L"Webcam tidak bisa dipakai. Apakah sedang dipakai program lain?"));
        return 0;
    }
    case WM_APP + 3: microphone_state(); return 0;
    case WM_APP + 2:
        if (!engine.recording) say(engine.shot_ok ? tr(L"The screenshot is saved in Videos\\NEX Studio.", L"Tangkapan layar tersimpan di Video\\NEX Studio.") : tr(L"The screenshot could not be saved.", L"Tangkapan layar tidak bisa disimpan."));
        return 0;
    case WM_PAINT: {
        PAINTSTRUCT p;
        paint_meters(BeginPaint(w, &p));
        EndPaint(w, &p);
        return 0;
    }
    case WM_DRAWITEM: paint_button(reinterpret_cast<const DRAWITEMSTRUCT *>(b)); return TRUE;
    case WM_CTLCOLORSTATIC: case WM_CTLCOLORBTN: case WM_CTLCOLOREDIT: case WM_CTLCOLORLISTBOX: return colours(m, a);
    case WM_CLOSE:
    case WM_ENDSESSION:
        if (m == WM_ENDSESSION && !a) return 0;
        engine.viewer.end();
        engine.end();  // finishes the file first, or it could not be played
        save_settings();
        DestroyWindow(w);
        return 0;
    case WM_DESTROY: PostQuitMessage(0); return 0;
    }
    return DefWindowProc(w, m, a, b);
}

// For the tests: nex-studio.exe --record FILE SECONDS [--window TITLE] [--text TEXT] [--picture FILE] [--camera] [--next-scene ...]
// [--stage] [--add-window TITLE X Y SIZE] [--text-at X Y SIZE] [--picture-at X Y SIZE], as parts of the video
// [--switch-every SECONDS] [--pause FROM SECONDS] [--size 720|1080] [--fps 60] [--volume PERCENT] [--microphone] [--own-format] [--raw-voice] [--no-computer] [--shot FILE]
// [--live ADDRESS, the key is in the variable NEX_STREAM_KEY] [--no-file]
static int record_once(int n, wchar_t **v) {
    double seconds = _wtof(v[3]), every = 0, pause_from = -1, pause_for = 0;
    find_sources();
    if (sources.empty()) return 3;
    Scene first;
    first.area = sources[0].area;
    std::vector<Scene> scenes{first};
    Options o;
    wstring shot;
    bool keep = true;
    for (int i = 4; i < n; i++) {
        wstring k = v[i], value = i + 1 < n ? v[i + 1] : L"";
        Scene &s = scenes.back();
        if (k == L"--microphone") o.microphone = true;
        else if (k == L"--own-format") o.own_format = true;
        else if (k == L"--no-computer") o.computer = false;
        else if (k == L"--raw-voice") o.gate = false;
        else if (k == L"--camera") s.camera = true;
        else if (k == L"--no-file") keep = false;
        else if (k == L"--live") {
            i++;
            engine.live = true;
            if (!engine.address.read(plain(value))) return 6;
            wchar_t key[400] = L"";
            GetEnvironmentVariable(L"NEX_STREAM_KEY", key, 400);
            engine.key = plain(key);
        }
        else if (k == L"--stage") {
            for (auto &x : sources) if (x.stage) s.stage = true, s.area = x.area;
        }
        else if ((k == L"--text-at" || k == L"--picture-at") && i + 3 < n) (k == L"--text-at" ? s.text_at : s.picture_at) = Place{_wtof(v[i + 1]), _wtof(v[i + 2]), _wtof(v[i + 3])}, i += 3;
        else if (k == L"--add-window" && i + 4 < n) {
            Extra e{nullptr, value, {_wtof(v[i + 2]), _wtof(v[i + 3]), _wtof(v[i + 4])}};
            for (auto &x : sources) if (x.window && x.name.find(value) != wstring::npos) e.window = x.window;
            if (!e.window) return 4;
            s.extras.push_back(e);
            i += 4;
        }
        else if (k == L"--next-scene") scenes.push_back(first);
        else if (k == L"--text") s.text = value, i++;
        else if (k == L"--picture") s.picture = value, i++;
        else if (k == L"--switch-every") every = _wtof(value.c_str()), i++;
        else if (k == L"--pause" && i + 2 < n) pause_from = _wtof(v[i + 1]), pause_for = _wtof(v[i + 2]), i += 2;
        else if (k == L"--size") o.size = _wtoi(value.c_str()), i++;
        else if (k == L"--fps") o.fps = _wtoi(value.c_str()), i++;
        else if (k == L"--volume") o.computer_volume = _wtoi(value.c_str()), i++;
        else if (k == L"--shot") shot = value, i++;
        else if (k == L"--window") {
            i++;
            for (auto &x : sources) if (x.window && x.name.find(value) != wstring::npos) s.window = x.window;
            if (!s.window) return 4;
        } else return 5;
    }
    engine.scenes = scenes;
    engine.options = o;
    engine.file = keep ? v[2] : L"";
    engine.show = false;
    engine.recording = engine.record = true;
    engine.start(nullptr);
    ULONGLONG begin = GetTickCount64();
    while (engine.recording && !engine.writing) Sleep(5);
    ULONGLONG waited = GetTickCount64() - begin;
    begin += waited;
    while (engine.recording) {
        double t = static_cast<double>(GetTickCount64() - begin) / 1000;
        if (t >= seconds) break;
        engine.pause = pause_from >= 0 && t >= pause_from && t < pause_from + pause_for;
        if (every > 0 || (!shot.empty() && t > 1)) {
            std::lock_guard<std::mutex> l(engine.lock);
            if (every > 0) engine.current = static_cast<size_t>(t / every) % scenes.size();
            if (!shot.empty() && t > 1) engine.shot = shot, shot.clear();
        }
        Sleep(20);
    }
    engine.end();
    // A program with a window has no output of its own, so the result goes next to the video.
    if (FILE *f = _wfopen((v[2] + wstring(L".txt")).c_str(), L"w, ccs=UTF-8")) {
        fwprintf(f, L"%ls\n%ls%ls\nlive %d %ls\nmade %d lost %d\n", engine.error.c_str(), engine.note.c_str(), engine.no_camera ? L" no camera" : L"", engine.live_state.load(), engine.live_reason.c_str(), engine.made.load(), engine.lost.load());
        fclose(f);
    }
    if (FILE *f = _wfopen((v[2] + wstring(L".start")).c_str(), L"w")) {
        fprintf(f, "%llu", waited);
        fclose(f);
    }
    return engine.error.empty() ? 0 : 1;
}

int WINAPI wWinMain(HINSTANCE app, HINSTANCE, PWSTR, int show) {
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    ULONG_PTR gdi;
    Gdiplus::GdiplusStartupInput input;
    Gdiplus::GdiplusStartup(&gdi, &input, nullptr);
    live::Network network;
    int n = 0;
    wchar_t **v = CommandLineToArgvW(GetCommandLine(), &n);
    if (n >= 4 && wstring(v[1]) == L"--record") return record_once(n, v);

    INITCOMMONCONTROLSEX controls{sizeof controls, ICC_STANDARD_CLASSES | ICC_BAR_CLASSES};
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
    c.lpfnWndProc = handle_live;
    c.lpszClassName = L"NexStudioLive";
    RegisterClassEx(&c);
    RECT r{0, 0, px(876), px(564)};
    const DWORD style = WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX;
    AdjustWindowRectExForDpi(&r, style, FALSE, 0, dpi);
    HWND w = CreateWindowEx(0, L"NexStudio", L"NEX Studio", style | WS_CLIPCHILDREN, CW_USEDEFAULT, CW_USEDEFAULT, r.right - r.left, r.bottom - r.top, nullptr, nullptr, app, nullptr);
    if (!w) return 2;
    BOOL dark = TRUE;
    DwmSetWindowAttribute(w, 20 /* DWMWA_USE_IMMERSIVE_DARK_MODE */, &dark, sizeof dark);
    ShowWindow(w, show);
    ACCEL key{FCONTROL | FVIRTKEY, 'R', RECORD};
    HACCEL keys = CreateAcceleratorTable(&key, 1);
    MSG m;
    while (GetMessage(&m, nullptr, 0, 0) > 0) {
        if (live_window ? IsDialogMessage(live_window, &m) : TranslateAccelerator(w, keys, &m) || IsDialogMessage(w, &m)) continue;
        TranslateMessage(&m);
        DispatchMessage(&m);
    }
    return 0;
}
