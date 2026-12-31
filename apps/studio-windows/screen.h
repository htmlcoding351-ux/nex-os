// The picture of a screen by Desktop Duplication. BitBlt from the screen waits for Windows to draw the next picture, about
// 20 ms each time; this does not wait. Included by nex-studio.cpp.
#pragma once

class Duplicate {
    RECT area{};
    Com<ID3D11Device> device;
    Com<ID3D11DeviceContext> context;
    Com<IDXGIOutputDuplication> output;
    Com<ID3D11Texture2D> copy;
    ULONGLONG tried = 0;
    bool there = false;  // a whole picture has arrived
    HGDIOBJ old = nullptr;
    HBITMAP bitmap = nullptr;
    BYTE *pixels = nullptr;

    void close() {
        there = false;
        output.reset();
        copy.reset();
        context.reset();
        device.reset();
        if (dc) {
            SelectObject(dc, old);
            DeleteObject(bitmap);
            DeleteDC(dc);
            dc = nullptr;
        }
    }

    bool open() {
        Com<IDXGIFactory1> factory;
        if (FAILED(CreateDXGIFactory1(IID_PPV_ARGS(&factory)))) return false;
        for (UINT a = 0;; a++) {
            Com<IDXGIAdapter1> adapter;
            if (FAILED(factory->EnumAdapters1(a, &adapter))) return false;
            for (UINT o = 0;; o++) {
                Com<IDXGIOutput> one;
                Com<IDXGIOutput1> more;
                DXGI_OUTPUT_DESC d;
                if (FAILED(adapter->EnumOutputs(o, &one))) break;
                if (FAILED(one->GetDesc(&d)) || !EqualRect(&d.DesktopCoordinates, &area)) continue;
                if (d.Rotation > DXGI_MODE_ROTATION_IDENTITY) return false;  // a turned screen arrives unturned
                if (FAILED(one->QueryInterface(IID_PPV_ARGS(&more)))
                    || FAILED(D3D11CreateDevice(adapter.p, D3D_DRIVER_TYPE_UNKNOWN, nullptr, 0, nullptr, 0, D3D11_SDK_VERSION, &device, nullptr, &context))
                    || FAILED(more->DuplicateOutput(device.p, &output))) return false;
                D3D11_TEXTURE2D_DESC t{};
                t.Width = area.right - area.left;
                t.Height = area.bottom - area.top;
                t.MipLevels = t.ArraySize = t.SampleDesc.Count = 1;
                t.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
                t.Usage = D3D11_USAGE_STAGING;
                t.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
                if (FAILED(device->CreateTexture2D(&t, nullptr, &copy))) return false;
                BITMAPINFO b{};
                b.bmiHeader = {sizeof(BITMAPINFOHEADER), static_cast<LONG>(t.Width), -static_cast<LONG>(t.Height), 1, 32, BI_RGB, 0, 0, 0, 0, 0};
                bitmap = CreateDIBSection(nullptr, &b, DIB_RGB_COLORS, reinterpret_cast<void **>(&pixels), nullptr, 0);
                if (!bitmap) return false;
                dc = CreateCompatibleDC(nullptr);
                old = SelectObject(dc, bitmap);
                return true;
            }
        }
    }

public:
    HDC dc = nullptr;  // the newest picture

    Duplicate() = default;
    Duplicate(const Duplicate &) = delete;
    Duplicate &operator=(const Duplicate &) = delete;
    ~Duplicate() { close(); }

    // False: there is no picture this way (yet), so take it in the old way.
    bool take(const RECT &from) {
        if (!EqualRect(&from, &area) || !output) {
            if (EqualRect(&from, &area) && GetTickCount64() - tried < 2000) return false;
            close();
            area = from;
            tried = GetTickCount64();
            if (!open()) {
                close();
                return false;
            }
        }
        DXGI_OUTDUPL_FRAME_INFO info{};
        Com<IDXGIResource> now;
        HRESULT r = output->AcquireNextFrame(0, &info, &now);
        if (r == DXGI_ERROR_WAIT_TIMEOUT) return there;  // nothing has changed
        if (FAILED(r)) {  // another resolution, a locked screen, a game that took the whole screen
            close();
            return false;
        }
        bool good = true;
        if (info.LastPresentTime.QuadPart) {  // otherwise only the mouse has moved
            Com<ID3D11Texture2D> picture;
            D3D11_MAPPED_SUBRESOURCE m;
            good = SUCCEEDED(now->QueryInterface(IID_PPV_ARGS(&picture)));
            if (good) context->CopyResource(copy.p, picture.p);
            good = good && SUCCEEDED(context->Map(copy.p, 0, D3D11_MAP_READ, 0, &m));
            if (good) {
                GdiFlush();
                size_t line = static_cast<size_t>(area.right - area.left) * 4;
                for (LONG y = 0; y < area.bottom - area.top; y++) memcpy(pixels + y * line, static_cast<BYTE *>(m.pData) + static_cast<size_t>(y) * m.RowPitch, line);
                context->Unmap(copy.p, 0);
                there = true;
            }
        }
        output->ReleaseFrame();
        if (!good) close();
        return good && there;
    }
};
