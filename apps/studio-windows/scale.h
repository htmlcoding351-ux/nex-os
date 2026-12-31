// Changes the size of a picture (4 bytes per pixel) smoothly, on all processors. StretchBlt with HALFTONE does it on one:
// 16 instead of 30 pictures per second at 1080p.
#pragma once
#include <emmintrin.h>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <thread>
#include <vector>

class Scaler {
    // Which pixels make up one new pixel, and how much of each (16384 is all).
    struct Axis {
        int taps = 0;
        std::vector<int> first;
        std::vector<short> part;
        Axis(int from, int to) {
            double step = static_cast<double>(from) / to, reach = std::max(1., step);
            taps = std::min(from, static_cast<int>(std::ceil(reach * 2)) + 1);
            first.resize(to);
            part.resize(static_cast<size_t>(to) * taps);
            std::vector<double> w(taps);
            for (int i = 0; i < to; i++) {
                double middle = (i + .5) * step - .5, all = 0;
                int begin = std::max(0, std::min(from - taps, static_cast<int>(std::ceil(middle - reach))));
                for (int k = 0; k < taps; k++) all += w[k] = std::max(0., 1 - std::abs(begin + k - middle) / reach);
                int rest = 16384, most = 0;
                short *p = &part[static_cast<size_t>(i) * taps];
                for (int k = 0; k < taps; k++) {
                    rest -= p[k] = static_cast<short>(std::lround(w[k] / all * 16384));
                    if (p[k] > p[most]) most = k;
                }
                p[most] = static_cast<short>(p[most] + rest);
                first[i] = begin;
            }
        }
    };

    void rows(const uint8_t *from, uint8_t *to, size_t line, int begin, int end) const {
        std::vector<uint8_t> room(static_cast<size_t>(fw) * 8 + 32);
        uint8_t *sum = room.data() + (16 - reinterpret_cast<uintptr_t>(room.data()) % 16) % 16;
        const __m128i zero = _mm_setzero_si128(), half = _mm_set1_epi16(16);
        for (int y = begin; y < end; y++) {
            memset(sum, 0, static_cast<size_t>(fw) * 8);
            for (int k = 0; k < down.taps; k++) {  // the rows, into numbers with 5 more bits
                short part = down.part[static_cast<size_t>(y) * down.taps + k];
                if (!part) continue;
                const __m128i p = _mm_set1_epi16(part);
                const uint8_t *row = from + static_cast<size_t>(down.first[y] + k) * fw * 4;
                for (int x = 0; x < fw; x += 2) {
                    __m128i v = _mm_unpacklo_epi8(_mm_loadl_epi64(reinterpret_cast<const __m128i *>(row + x * 4)), zero);
                    __m128i *s = reinterpret_cast<__m128i *>(sum + x * 8);
                    _mm_store_si128(s, _mm_add_epi16(_mm_load_si128(s), _mm_mulhi_epi16(_mm_slli_epi16(v, 7), p)));
                }
            }
            uint8_t *out = to + y * line;
            for (int x = 0; x < tw; x++, out += 4) {
                const short *part = &across.part[static_cast<size_t>(x) * across.taps];
                const uint8_t *s = sum + static_cast<size_t>(across.first[x]) * 8;
                __m128i v = half;
                for (int k = 0; k < across.taps; k++)
                    v = _mm_add_epi16(v, _mm_mulhi_epi16(_mm_slli_epi16(_mm_loadl_epi64(reinterpret_cast<const __m128i *>(s + k * 8)), 2), _mm_set1_epi16(part[k])));
                int pixel = _mm_cvtsi128_si32(_mm_packus_epi16(_mm_srli_epi16(v, 5), zero));
                memcpy(out, &pixel, 4);
            }
        }
    }

public:
    const int fw, fh, tw, th;

    // The width of the old picture must be even.
    Scaler(int fw, int fh, int tw, int th) : fw(fw), fh(fh), tw(tw), th(th), across(fw, tw), down(fh, th) {}

    // line: how many bytes the rows of the new picture are apart.
    void run(const uint8_t *from, uint8_t *to, size_t line) const {
        int n = std::max(1, std::min(8, static_cast<int>(std::thread::hardware_concurrency())));
        std::vector<std::thread> more;
        for (int i = 1; i < n; i++) more.emplace_back([=] { rows(from, to, line, th * i / n, th * (i + 1) / n); });
        rows(from, to, line, 0, th / n);
        for (auto &t : more) t.join();
    }

private:
    Axis across, down;
};
