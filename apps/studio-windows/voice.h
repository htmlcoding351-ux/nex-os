// Makes a voice clear: quiet microphones, such as those built into laptops, become louder, and the noise of the room between
// two sentences goes away. Plain arithmetic without Windows, so that tests/apps/voice_test.cpp can run anywhere.
#pragma once
#include <algorithm>
#include <cmath>
#include <vector>

class Voice {
    float loud = 0, room = 30, open = 0, boost = 1;  // values of 16 bits: 32767 is the loudest

public:
    // One value at 48 kHz. Noise is what never stops, so the limit follows the quietest moments of the last seconds: a fixed
    // one cut off every word of a quiet microphone.
    float next(float v) {
        loud = std::max(std::fabs(v), loud * 0.99995f);  // about 0.3 s to become half as loud
        if (loud < room) room += (loud - room) * 0.0005f;
        else room *= 1.0000048f;  // twice as much after 3 s
        room = std::max(8.f, std::min(280.f, room));
        bool speaks = loud > std::max(40.f, room * 2.5f);  // never more than 700, which is -33 dB
        open += ((speaks ? 1.f : 0.f) - open) * (speaks ? 0.01f : 0.0003f);
        if (speaks) {
            float want = std::max(1.f, std::min(8.f, 8000 / loud));
            boost += (want - boost) * (want < boost ? 0.002f : 0.00002f);
        }
        if (std::fabs(v) * boost > 30000) boost = std::max(1.f, 30000 / std::fabs(v));
        return v * open * boost;
    }
};

// Turns what a microphone delivers into one channel at 48 kHz. Laptops have two to four microphones, and some of the channels
// can be empty or opposite to each other, so the loudest one is taken instead of a mixture.
class OneChannel {
    std::vector<double> power;
    size_t chosen = 0;
    double at = 0;
    float last = 0;

public:
    template <class Out> void add(const float *data, size_t frames, size_t channels, double rate, Out out) {
        power.resize(channels);
        for (size_t c = 0; c < channels; c++) {
            double sum = 0;
            for (size_t i = 0; i < frames; i++) sum += static_cast<double>(data[i * channels + c]) * data[i * channels + c];
            power[c] = power[c] * 0.95 + sum;
        }
        for (size_t c = 0; c < channels; c++) if (power[c] > 4 * power[chosen]) chosen = c;
        const double step = rate / 48000;
        for (size_t i = 0; i < frames; i++) {
            float v = data[i * channels + chosen];
            for (; at < 1; at += step) out(last + (v - last) * static_cast<float>(at));
            at -= 1;
            last = v;
        }
    }
};
