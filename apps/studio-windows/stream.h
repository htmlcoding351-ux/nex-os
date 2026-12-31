// Turns the pictures and the sound of NEX Studio into H.264 and AAC with the encoders of Windows, and hands them to the live stream.
// Works in its own thread, so that neither the encoder nor the network can hold up the recording. Included by nex-studio.cpp.
#pragma once

// One encoder of Media Foundation: in goes a sample, out come none, one or more.
struct Encoder {
    Com<IMFTransform> mft;
    const wchar_t *what = tr(L"The encoder for the live stream cannot be started", L"Pembuat video untuk siaran tidak bisa dijalankan");

    void type(IMFMediaType *t, bool input) { need(input ? mft->SetInputType(0, t, 0) : mft->SetOutputType(0, t, 0), what); }
    void begin() {
        need(mft->ProcessMessage(MFT_MESSAGE_NOTIFY_BEGIN_STREAMING, 0), what);
        need(mft->ProcessMessage(MFT_MESSAGE_NOTIFY_START_OF_STREAM, 0), what);
    }
    // f(data, size, time, whole picture)
    template <class F> void take(F f) {
        while (true) {
            MFT_OUTPUT_STREAM_INFO info{};
            need(mft->GetOutputStreamInfo(0, &info), what);
            Com<IMFSample> sample;
            Com<IMFMediaBuffer> buffer;
            MFT_OUTPUT_DATA_BUFFER out{};
            if (!(info.dwFlags & (MFT_OUTPUT_STREAM_PROVIDES_SAMPLES | MFT_OUTPUT_STREAM_CAN_PROVIDE_SAMPLES))) {
                need(MFCreateSample(&sample), what);
                need(MFCreateMemoryBuffer(std::max<DWORD>(info.cbSize, 1 << 16), &buffer), what);
                need(sample->AddBuffer(buffer.p), what);
                out.pSample = sample.p;
            }
            DWORD status = 0;
            HRESULT r = mft->ProcessOutput(0, 1, &out, &status);
            if (out.pEvents) out.pEvents->Release();
            if (r == MF_E_TRANSFORM_NEED_MORE_INPUT) return;
            if (r == MF_E_TRANSFORM_STREAM_CHANGE) {
                Com<IMFMediaType> t;
                need(mft->GetOutputAvailableType(0, 0, &t), what);
                type(t.p, false);
                continue;
            }
            need(r, what);
            if (!sample) sample.p = out.pSample;  // now ours to release
            Com<IMFMediaBuffer> all;
            BYTE *data;
            DWORD size = 0;
            LONGLONG at = 0;
            need(sample->ConvertToContiguousBuffer(&all), what);
            sample->GetSampleTime(&at);
            need(all->Lock(&data, nullptr, &size), what);
            if (size) f(data, size, at, MFGetAttributeUINT32(sample.p, MFSampleExtension_CleanPoint, 0) != 0);
            all->Unlock();
        }
    }
    template <class Fill, class F> void put(DWORD size, LONGLONG at, LONGLONG lasts, Fill fill, F f) {
        Com<IMFSample> sample;
        Com<IMFMediaBuffer> buffer;
        BYTE *to;
        need(MFCreateMemoryBuffer(size, &buffer), what);
        need(buffer->Lock(&to, nullptr, nullptr), what);
        fill(to);
        buffer->Unlock();
        buffer->SetCurrentLength(size);
        need(MFCreateSample(&sample), what);
        sample->AddBuffer(buffer.p);
        sample->SetSampleTime(at);
        sample->SetSampleDuration(lasts);
        HRESULT r = mft->ProcessInput(0, sample.p, 0);
        if (r == MF_E_NOTACCEPTING) {
            take(f);
            r = mft->ProcessInput(0, sample.p, 0);
        }
        need(r, what);
        take(f);
    }
};

struct Stream {
    live::Live out;
    int w, h, fps;
    std::atomic<bool> failed{false};
    wstring error;  // to be read when it has failed

    static int bits(int h, int fps) {  // Twitch takes at most 6 Mbit/s
        int b = h > 720 ? 4500000 : 3000000;
        return fps > 30 ? b / 3 * 4 : b;
    }

    Stream(const live::Address &to, const std::string &key, int w, int h, int fps) : out(to, key), w(w), h(h), fps(fps) {
        thread = std::thread([this] {
            CoInitializeEx(nullptr, COINIT_MULTITHREADED);
            try {
                work();
            } catch (const Failure &f) {
                wchar_t code[32];
                swprintf(code, 32, L" (0x%08lX)", static_cast<unsigned long>(f.code));
                error = f.what + wstring(code);
                failed = true;
            }
            CoUninitialize();
        });
    }
    ~Stream() { finish(); }

    void picture(const BYTE *pixels, LONGLONG at) {
        Job j{true, {}, at};
        {
            std::lock_guard<std::mutex> l(lock);
            if (pictures >= 3) return;  // the computer is too slow; the stream goes on with the next one
            if (!spare.empty()) j.data = std::move(spare.back()), spare.pop_back();
        }
        j.data.assign(pixels, pixels + static_cast<size_t>(w) * h * 4);
        add(std::move(j));
    }
    void samples(const short *pcm, size_t n, LONGLONG at) {
        const BYTE *b = reinterpret_cast<const BYTE *>(pcm);
        add(Job{false, std::vector<BYTE>(b, b + n * 4), at});
    }
    void finish() {
        {
            std::lock_guard<std::mutex> l(lock);
            over = true;
        }
        wake.notify_all();
        if (thread.joinable()) thread.join();
        out.finish();
    }

private:
    struct Job { bool video; std::vector<BYTE> data; LONGLONG at; };
    std::thread thread;
    std::mutex lock;
    std::condition_variable wake;
    std::deque<Job> jobs;
    std::vector<std::vector<BYTE>> spare;
    int pictures = 0;
    bool over = false;

    void add(Job &&j) {
        std::lock_guard<std::mutex> l(lock);
        if (failed || over) return;
        pictures += j.video;
        jobs.push_back(std::move(j));
        wake.notify_all();
    }

    static void set(ICodecAPI *a, const GUID &key, UINT32 value, bool yes_no = false) {
        VARIANT v;
        VariantInit(&v);
        if (yes_no) v.vt = VT_BOOL, v.boolVal = value ? VARIANT_TRUE : VARIANT_FALSE;
        else v.vt = VT_UI4, v.ulVal = value;
        a->SetValue(&key, &v);  // an encoder without this setting works too
    }

    void size(IMFMediaType *t, const GUID &kind) {
        t->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video);
        t->SetGUID(MF_MT_SUBTYPE, kind);
        t->SetUINT32(MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive);
        t->SetUINT32(MF_MT_YUV_MATRIX, MFVideoTransferMatrix_BT709);
        t->SetUINT32(MF_MT_VIDEO_NOMINAL_RANGE, MFNominalRange_16_235);
        MFSetAttributeSize(t, MF_MT_FRAME_SIZE, w, h);
        MFSetAttributeRatio(t, MF_MT_FRAME_RATE, fps, 1);
        MFSetAttributeRatio(t, MF_MT_PIXEL_ASPECT_RATIO, 1, 1);
    }

    // Blue, green, red, nothing -> NV12 with the colours of HD video.
    void convert(const BYTE *from, BYTE *y) const {
        BYTE *uv = y + static_cast<size_t>(w) * h;
        for (int r = 0; r < h; r++) {
            const BYTE *p = from + static_cast<size_t>(r) * w * 4;
            for (int x = 0; x < w; x++, p += 4) *y++ = static_cast<BYTE>(16 + ((p[0] * 4064 + p[1] * 40254 + p[2] * 11966 + 32768) >> 16));
        }
        for (int r = 0; r < h; r += 2) {
            const BYTE *a = from + static_cast<size_t>(r) * w * 4, *b = a + static_cast<size_t>(w) * 4;
            for (int x = 0; x < w; x += 2, a += 8, b += 8) {
                int blue = a[0] + a[4] + b[0] + b[4], green = a[1] + a[5] + b[1] + b[5], red = a[2] + a[6] + b[2] + b[6];
                *uv++ = static_cast<BYTE>(128 + ((blue * 28784 - green * 22189 - red * 6595 + (1 << 17)) >> 18));
                *uv++ = static_cast<BYTE>(128 + ((red * 28784 - green * 26145 - blue * 2639 + (1 << 17)) >> 18));
            }
        }
    }

    void work() {
        Encoder video, audio;
        need(CoCreateInstance(__uuidof(CMSH264EncoderMFT), nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&video.mft)), video.what);
        Com<ICodecAPI> api;
        const GUID codec_api{0x901db4c7, 0x31ce, 0x41a2, {0x85, 0xdc, 0x8f, 0xa0, 0xbf, 0x41, 0xb8, 0xda}};  // the headers of MinGW lack it
        video.mft->QueryInterface(codec_api, reinterpret_cast<void **>(&api));
        const UINT32 rate = static_cast<UINT32>(bits(h, fps));
        if (api) {
            set(api.p, CODECAPI_AVEncCommonRateControlMode, eAVEncCommonRateControlMode_CBR);
            set(api.p, CODECAPI_AVEncCommonMeanBitRate, rate);
            set(api.p, CODECAPI_AVEncMPVGOPSize, static_cast<UINT32>(fps * 2));  // the services want a whole picture every two seconds
            set(api.p, CODECAPI_AVEncMPVDefaultBPictureCount, 0);
            set(api.p, CODECAPI_AVLowLatencyMode, 1, true);
        }
        Com<IMFMediaType> vo, vi, ao, ai;
        need(MFCreateMediaType(&vo), video.what);
        size(vo.p, MFVideoFormat_H264);
        vo->SetUINT32(MF_MT_AVG_BITRATE, rate);
        vo->SetUINT32(MF_MT_MPEG2_PROFILE, eAVEncH264VProfile_Main);
        video.type(vo.p, false);
        need(MFCreateMediaType(&vi), video.what);
        size(vi.p, MFVideoFormat_NV12);
        video.type(vi.p, true);
        video.begin();

        need(CoCreateInstance(__uuidof(AACMFTEncoder), nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&audio.mft)), audio.what);
        need(MFCreateMediaType(&ai), audio.what);
        WAVEFORMATEX f{WAVE_FORMAT_PCM, 2, RATE, RATE * 4, 4, 16, 0};
        need(MFInitMediaTypeFromWaveFormatEx(ai.p, &f, sizeof f), audio.what);
        audio.type(ai.p, true);
        need(MFCreateMediaType(&ao), audio.what);
        ao->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Audio);
        ao->SetGUID(MF_MT_SUBTYPE, MFAudioFormat_AAC);
        ao->SetUINT32(MF_MT_AUDIO_BITS_PER_SAMPLE, 16);
        ao->SetUINT32(MF_MT_AUDIO_SAMPLES_PER_SECOND, RATE);
        ao->SetUINT32(MF_MT_AUDIO_NUM_CHANNELS, 2);
        ao->SetUINT32(MF_MT_AUDIO_AVG_BYTES_PER_SECOND, 16000);
        ao->SetUINT32(MF_MT_AAC_PAYLOAD_TYPE, 0);  // without a head in every part
        audio.type(ao.p, false);
        audio.begin();

        auto picture_out = [&](const BYTE *b, DWORD n, LONGLONG at, bool whole) {
            if (!out.started) {  // some versions of Windows give the head only here
                Com<IMFMediaType> now;
                UINT8 *head = nullptr;
                UINT32 size = 0;
                if (SUCCEEDED(video.mft->GetOutputCurrentType(0, &now)) && SUCCEEDED(now->GetAllocatedBlob(MF_MT_MPEG_SEQUENCE_HEADER, &head, &size))) {
                    std::vector<BYTE> both(head, head + size);
                    CoTaskMemFree(head);
                    both.insert(both.end(), b, b + n);
                    return out.picture(both.data(), both.size(), at / 10000, whole, w, h, fps);
                }
            }
            out.picture(b, n, at / 10000, whole, w, h, fps);
        };
        auto sound_out = [&](const BYTE *b, DWORD n, LONGLONG at, bool) { out.sound(b, n, at / 10000); };
        while (true) {
            Job j;
            {
                std::unique_lock<std::mutex> l(lock);
                wake.wait(l, [&] { return over || !jobs.empty(); });
                if (over) return;
                j = std::move(jobs.front());
                jobs.pop_front();
            }
            if (j.video) {
                if (out.want_key.exchange(false) && api) set(api.p, CODECAPI_AVEncVideoForceKeyFrame, 1);
                video.put(static_cast<DWORD>(w * h * 3 / 2), j.at, SECOND / fps, [&](BYTE *to) { convert(j.data.data(), to); }, picture_out);
                std::lock_guard<std::mutex> l(lock);
                pictures--;
                spare.push_back(std::move(j.data));
            } else {
                LONGLONG n = static_cast<LONGLONG>(j.data.size() / 4);
                audio.put(static_cast<DWORD>(j.data.size()), j.at, n * SECOND / RATE, [&](BYTE *to) { memcpy(to, j.data.data(), j.data.size()); }, sound_out);
            }
        }
    }
};
