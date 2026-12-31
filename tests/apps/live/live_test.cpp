// Sends H.264 and AAC files as a live stream, in the time of a clock: live_test URL KEY VIDEO.h264 AUDIO.aac FPS SECONDS
#define _WIN32_WINNT 0x0A00
#define NOMINMAX
#define UNICODE
#include <winsock2.h>
#include <windows.h>
#include <cstdio>
#include "../../../apps/studio-windows/live.h"

static live::Bytes file(const char *name) {
    live::Bytes b;
    if (FILE *f = fopen(name, "rb")) {
        uint8_t x[65536];
        for (size_t n; (n = fread(x, 1, sizeof x, f)) > 0;) b.insert(b.end(), x, x + n);
        fclose(f);
    }
    return b;
}

int main(int, char **a) {
    live::Network network;
    live::Address to;
    if (!to.read(a[1])) return printf("address: wrong\n"), 0;
    live::Bytes v = file(a[3]), s = file(a[4]);
    int fps = atoi(a[5]);
    std::vector<live::Bytes> pictures, sounds;
    size_t from = SIZE_MAX;
    for (size_t i = 0; i + 4 < v.size(); i++) if (!v[i] && !v[i + 1] && !v[i + 2] && v[i + 3] == 1 && (v[i + 4] & 31) == 9) {
        if (from != SIZE_MAX) pictures.emplace_back(v.begin() + from, v.begin() + i);
        from = i;
    }
    for (size_t i = 0; i + 7 < s.size();) {
        size_t n = (s[i + 3] & 3) << 11 | s[i + 4] << 3 | s[i + 5] >> 5;
        sounds.emplace_back(s.begin() + i + 7, s.begin() + i + n);
        i += n;
    }
    live::Live live(to, a[2]);
    auto begin = std::chrono::steady_clock::now();
    auto us = [&] { return std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now() - begin).count(); };
    int state = -1;
    for (long long p = 0, n = 0;;) {
        long long t = us();
        if (t > atoll(a[6]) * 1000000 || live.state == live::FAILED) break;
        for (; p * 1000000 / fps <= t; p++) {
            const live::Bytes &b = pictures[p % pictures.size()];
            bool key = false;
            for (size_t i = 0; i + 3 < b.size() && !key; i++) key = !b[i] && !b[i + 1] && b[i + 2] == 1 && (b[i + 3] & 31) == 5;
            live.picture(b.data(), b.size(), p * 1000 / fps, key, 640, 360, fps);
        }
        for (; n * 1024 * 1000000 / 48000 <= t; n++) live.sound(sounds[n % sounds.size()].data(), sounds[n % sounds.size()].size(), n * 1024 * 1000 / 48000);
        if (live.state != state) printf("%.1f state %d %s\n", t / 1e6, state = live.state, live.reason().c_str());
        Sleep(5);
    }
    live.finish();
    printf("end state %d %s sent %lld dropped %d\n", live.state.load(), live.reason().c_str(), live.sent.load(), live.dropped.load());
}
