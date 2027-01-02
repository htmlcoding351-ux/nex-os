// Sound of the computer or of a microphone, always delivered as 48 kHz stereo.
#pragma once
#include "voice.h"

enum class Mic { OFF, WORKS, DENIED, MISSING, BROKEN, MUTED, SILENT };

struct MicrophoneDevice {
    wstring id, name;
};

static const PROPERTYKEY FRIENDLY_NAME{{0xa45c254e, 0xdf1c, 0x4efd, {0x80, 0x20, 0x67, 0xd1, 0x46, 0xa8, 0x50, 0xe0}}, 14};  // PKEY_Device_FriendlyName

static std::vector<MicrophoneDevice> microphones() {
    std::vector<MicrophoneDevice> found;
    Com<IMMDeviceEnumerator> all;
    Com<IMMDeviceCollection> list;
    UINT n = 0;
    if (FAILED(CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_ALL, IID_PPV_ARGS(&all))) ||
        FAILED(all->EnumAudioEndpoints(eCapture, DEVICE_STATE_ACTIVE, &list)) || FAILED(list->GetCount(&n))) return found;
    for (UINT i = 0; i < n; i++) {
        Com<IMMDevice> device;
        Com<IPropertyStore> store;
        LPWSTR id = nullptr;
        if (FAILED(list->Item(i, &device)) || FAILED(device->GetId(&id))) continue;
        MicrophoneDevice m{id, L"?"};
        CoTaskMemFree(id);
        PROPVARIANT v;
        PropVariantInit(&v);
        if (SUCCEEDED(device->OpenPropertyStore(STGM_READ, &store)) && SUCCEEDED(store->GetValue(FRIENDLY_NAME, &v)) && v.vt == VT_LPWSTR) m.name = v.pwszVal;
        PropVariantClear(&v);
        found.push_back(m);
    }
    return found;
}

struct Input {
    Com<IAudioClient> client;
    Com<IAudioCaptureClient> capture;
    Com<IAudioEndpointVolume> level;
    std::deque<short> waiting;
    bool flowing = false, voice_only = false;
    wstring name;  // of the microphone that is used
    Voice voice;

private:
    std::vector<BYTE> own;  // the format of the device, when Windows could not convert it
    OneChannel one;
    std::vector<float> part;
    ULONGLONG heard = 0;

    HRESULT prepare(IMMDevice *device, bool loopback, bool own_format) {
        capture.reset(), client.reset();
        own.clear();
        HRESULT r = device->Activate(__uuidof(IAudioClient), CLSCTX_ALL, nullptr, reinterpret_cast<void **>(&client));
        if (FAILED(r)) return r;
        WAVEFORMATEX f{WAVE_FORMAT_PCM, 2, RATE, RATE * 4, 4, 16, 0};
        if (own_format) {
            WAVEFORMATEX *mix = nullptr;
            if (FAILED(r = client->GetMixFormat(&mix))) return r;
            own.assign(reinterpret_cast<BYTE *>(mix), reinterpret_cast<BYTE *>(mix) + sizeof *mix + mix->cbSize);
            CoTaskMemFree(mix);
            // Windows mixes with 32 bit floating point numbers; nothing else is expected here.
            if (format()->wBitsPerSample != 32 || !format()->nChannels || !format()->nSamplesPerSec) return AUDCLNT_E_UNSUPPORTED_FORMAT;
            r = client->Initialize(AUDCLNT_SHAREMODE_SHARED, 0, SECOND, 0, format(), nullptr);
        } else {
            DWORD flags = AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM | AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY | (loopback ? AUDCLNT_STREAMFLAGS_LOOPBACK : 0);
            r = client->Initialize(AUDCLNT_SHAREMODE_SHARED, flags, SECOND, 0, &f, nullptr);
        }
        if (SUCCEEDED(r)) r = client->GetService(IID_PPV_ARGS(&capture));
        return SUCCEEDED(r) ? client->Start() : r;
    }
    const WAVEFORMATEX *format() const { return reinterpret_cast<const WAVEFORMATEX *>(own.data()); }

public:
    bool open_computer() {
        Com<IMMDeviceEnumerator> all;
        Com<IMMDevice> device;
        return SUCCEEDED(CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_ALL, IID_PPV_ARGS(&all))) &&
               SUCCEEDED(all->GetDefaultAudioEndpoint(eRender, eConsole, &device)) && SUCCEEDED(prepare(device.p, true, false));
    }

    // The chosen microphone, else the one Windows prefers, else the first that works.
    Mic open_microphone(const wstring &chosen, bool own_format = false) {
        voice_only = true;
        Com<IMMDeviceEnumerator> all;
        if (FAILED(CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_ALL, IID_PPV_ARGS(&all)))) return Mic::BROKEN;
        std::vector<MicrophoneDevice> list = microphones();
        if (list.empty()) return Mic::MISSING;
        std::vector<wstring> order{chosen};
        for (ERole role : {eConsole, eCommunications}) {
            Com<IMMDevice> device;
            LPWSTR id = nullptr;
            if (SUCCEEDED(all->GetDefaultAudioEndpoint(eCapture, role, &device)) && SUCCEEDED(device->GetId(&id))) order.push_back(id);
            CoTaskMemFree(id);
        }
        for (auto &m : list) order.push_back(m.id);
        for (auto &id : order) {
            auto m = std::find_if(list.begin(), list.end(), [&](const MicrophoneDevice &x) { return x.id == id; });
            Com<IMMDevice> device;
            if (m == list.end() || FAILED(all->GetDevice(id.c_str(), &device))) continue;
            HRESULT r = prepare(device.p, false, own_format);
            if (FAILED(r) && r != E_ACCESSDENIED && !own_format) r = prepare(device.p, false, true);
            if (r == E_ACCESSDENIED) return Mic::DENIED;  // the same for all of them
            if (FAILED(r)) continue;
            name = m->name;
            level.reset();
            device->Activate(__uuidof(IAudioEndpointVolume), CLSCTX_ALL, nullptr, reinterpret_cast<void **>(&level));
            heard = GetTickCount64();
            return Mic::WORKS;
        }
        return Mic::BROKEN;
    }

    // Some laptops switch the microphone off with a key; then it sends nothing but zeros.
    Mic state() {
        BOOL mute = FALSE;
        float volume = 1;
        if (level) level->GetMute(&mute), level->GetMasterVolumeLevelScalar(&volume);
        if (mute || volume < 0.01f) return Mic::MUTED;
        return GetTickCount64() - heard > 3000 ? Mic::SILENT : Mic::WORKS;
    }

    // False when the device is gone.
    bool read() {
        UINT32 packet = 0;
        HRESULT r;
        while (SUCCEEDED(r = capture->GetNextPacketSize(&packet)) && packet) {
            BYTE *data;
            UINT32 frames;
            DWORD flags;
            if ((r = capture->GetBuffer(&data, &frames, &flags, nullptr, nullptr)) != S_OK) break;
            bool silent = flags & AUDCLNT_BUFFERFLAGS_SILENT;
            if (voice_only) {
                size_t channels = own.empty() ? 2 : format()->nChannels;
                part.assign(frames * channels, 0);
                if (!silent) for (size_t i = 0; i < part.size(); i++) {
                    part[i] = own.empty() ? reinterpret_cast<const short *>(data)[i] : reinterpret_cast<const float *>(data)[i] * 32767;
                    if (std::fabs(part[i]) >= 1) heard = GetTickCount64();
                }
                one.add(part.data(), frames, channels, own.empty() ? RATE : format()->nSamplesPerSec, [&](float v) {
                    waiting.insert(waiting.end(), 2, static_cast<short>(std::max(-32767.f, std::min(32767.f, v))));
                });
            } else if (silent) {
                waiting.insert(waiting.end(), frames * 2, 0);
            } else {
                auto *s = reinterpret_cast<const short *>(data);
                waiting.insert(waiting.end(), s, s + frames * 2);
            }
            capture->ReleaseBuffer(frames);
        }
        const size_t most = RATE * 2 / 2;  // half a second: the clocks of the sound card and the computer differ a little
        if (waiting.size() > most) waiting.erase(waiting.begin(), waiting.end() - RATE * 2 / 10);
        return SUCCEEDED(r);
    }

    // Windows sends nothing while the computer is silent, so sound starts to flow once a tenth of a second is there.
    // Returns the loudest value.
    int mix(std::vector<int> &out, int volume, bool clear) {
        if (!flowing && waiting.size() < RATE * 2 / 10) return 0;
        flowing = waiting.size() >= out.size();
        size_t n = std::min(out.size(), waiting.size()) & ~static_cast<size_t>(1);
        int peak = 0;
        for (size_t i = 0; i < n; i += 2) {
            float gain = volume / 100.f, left = waiting[i], right = waiting[i + 1];
            if (clear) left = right = voice.next(left);
            out[i] += static_cast<int>(left * gain);
            out[i + 1] += static_cast<int>(right * gain);
            peak = std::max(peak, static_cast<int>(std::max(std::fabs(left), std::fabs(right)) * gain));
        }
        waiting.erase(waiting.begin(), waiting.begin() + static_cast<std::ptrdiff_t>(n));
        return peak;
    }
};
