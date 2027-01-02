// Tests apps/studio-windows/voice.h with made-up sounds: g++ -std=c++17 voice_test.cpp && ./a.out
#include "../../apps/studio-windows/voice.h"
#include <cstdio>
#include <random>

static int fails = 0;
static void check(const char *label, bool ok, double detail) {
    fails += !ok;
    printf("%s %s: %.4g\n", ok ? "ok  " : "FAIL", label, detail);
}

// Words of 0.4 s with pauses of 0.3 s, and a longer pause now and then, over the noise of a room. Returns the loudness (effective value) of the words and of the long pauses.
struct Result { double words, pauses, most; };
static Result talk(float voice, float noise, int seconds) {
    std::mt19937 random(7);
    std::normal_distribution<float> hiss(0, noise / 3);
    Voice v;
    double words = 0, pauses = 0, most = 0;
    long nw = 0, np = 0;
    for (long i = 0; i < 48000L * seconds; i++) {
        double t = i / 48000., cycle = std::fmod(t, 7.0), word = std::fmod(cycle, 0.7);
        bool speaks = cycle < 4.2 && word < 0.4;
        float x = hiss(random) + (speaks ? voice * static_cast<float>(std::sin(2 * M_PI * 180 * t) * std::sin(M_PI * word / 0.4)) : 0);
        float y = v.next(x);
        most = std::max<double>(most, std::fabs(y));
        if (t < 7) continue;  // it has to get to know the room first
        if (speaks) words += y * y, nw++;
        if (cycle > 6) pauses += y * y, np++;
    }
    return {std::sqrt(words / nw), std::sqrt(pauses / np), most};
}

int main() {
    Result quiet = talk(200, 20, 35);  // -44 dB, as many built-in microphones: the version before cut all of it off
    check("a quiet laptop microphone is heard, and louder", quiet.words > 400, quiet.words);
    check("its noise stays away between sentences", quiet.pauses < 12, quiet.pauses);
    Result fan = talk(3000, 250, 35);
    check("a normal voice next to a fan is heard", fan.words > 1000, fan.words);
    check("the fan is not heard between sentences", fan.pauses < 60, fan.pauses);
    Result loud = talk(30000, 50, 35);
    check("a loud voice is neither louder nor cut off", loud.most <= 32767 && loud.words > 9000, loud.most);
    Voice v;
    double sum = 0;
    for (int i = 0; i < 48000 * 30; i++) {
        double y = v.next(static_cast<float>(3000 * std::sin(i * 0.05)));
        if (i > 48000 * 25) sum += y * y;
    }
    check("a note that never stops is not taken for noise", std::sqrt(sum / (48000 * 5)) > 2000, std::sqrt(sum / (48000 * 5)));

    // Four channels at 44.1 kHz; only the third has the voice, the first is opposite to nothing but hiss.
    OneChannel one;
    std::vector<float> in, out;
    for (int i = 0; i < 44100; i++) for (int c = 0; c < 4; c++) in.push_back(c == 2 ? 5000 * static_cast<float>(std::sin(2 * M_PI * 441 * i / 44100.)) : static_cast<float>(i % 7));
    for (size_t at = 0; at < 44100; at += 441) one.add(&in[at * 4], 441, 4, 44100, [&](float x) { out.push_back(x); });
    check("another sample rate becomes 48 kHz", std::abs(static_cast<int>(out.size()) - 48000) < 3, static_cast<double>(out.size()));
    int crossings = 0;
    float top = 0;
    for (size_t i = 4801; i < out.size(); i++) crossings += out[i - 1] < 0 && out[i] >= 0, top = std::max(top, out[i]);
    check("the channel with the voice is taken, at the right pitch", std::abs(crossings - 397) < 3 && top > 4900, crossings);
    return fails ? 1 : 0;
}
