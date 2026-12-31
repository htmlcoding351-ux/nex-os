// The live stream of NEX Studio for Windows: RTMP and RTMPS with the TLS of Windows (Schannel), and a queue that survives a bad network.
// The same design as Rtmp.java and Live.java of the Android version. Include after windows.h.
#pragma once
#include <winsock2.h>
#include <ws2tcpip.h>
#define SECURITY_WIN32
#include <security.h>
#include <wincrypt.h>
#include <schannel.h>
#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <cstring>
#include <deque>
#include <functional>
#include <map>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

namespace live {

using Bytes = std::vector<uint8_t>;
struct Broken { std::string why; bool refused = false; };  // refused: the server answered, and said no

static inline std::string code(const char *what, long n) {
    char b[80];
    snprintf(b, sizeof b, "%s 0x%lX", what, static_cast<unsigned long>(n));
    return b;
}

// ---- A connection, with or without TLS ------------------------------------------------------------------------------------

class Wire {
    SOCKET s = INVALID_SOCKET;
    bool secure = false, have_credentials = false, have_context = false;
    CredHandle credentials{};
    CtxtHandle context{};
    SecPkgContext_StreamSizes sizes{};
    Bytes raw, clear;  // received: still encrypted, and ready to read
    size_t at = 0;

    std::atomic<bool> closing{false};
    std::atomic<int> patience{10000};  // milliseconds to wait for an answer; 0: for ever

    // The socket never blocks, so that close() from another thread and a dead network are always noticed.
    void wait(bool to_write, int most) {
        for (int waited = 0; !closing; waited += 200) {
            if (most && waited >= most) throw Broken{to_write ? "The network takes nothing any more" : "The server does not answer"};
            fd_set f;
            FD_ZERO(&f);
            FD_SET(s, &f);
            timeval t{0, 200000};
            int n = select(0, to_write ? nullptr : &f, to_write ? &f : nullptr, nullptr, &t);
            if (n > 0) return;
            if (n < 0) throw Broken{code("Network", WSAGetLastError())};
        }
        throw Broken{"Closed"};
    }
    size_t receive(uint8_t *to, size_t most) {
        while (true) {
            int n = recv(s, reinterpret_cast<char *>(to), static_cast<int>(most), 0);
            if (n > 0) return static_cast<size_t>(n);
            if (n == 0) throw Broken{"The server closed the connection"};
            if (WSAGetLastError() != WSAEWOULDBLOCK) throw Broken{code("Network", WSAGetLastError())};
            wait(false, patience);
        }
    }
    void more() {
        size_t old = raw.size();
        raw.resize(old + 16384);
        size_t n;
        try {
            n = receive(raw.data() + old, 16384);
        } catch (const Broken &) {
            raw.resize(old);
            throw;
        }
        raw.resize(old + n);
    }
    void send_all(const uint8_t *p, size_t n) {
        while (n) {
            int k = ::send(s, reinterpret_cast<const char *>(p), static_cast<int>(std::min<size_t>(n, 1 << 20)), 0);
            if (k < 0 && WSAGetLastError() == WSAEWOULDBLOCK) {
                wait(true, 10000);
                continue;
            }
            if (k <= 0) throw Broken{code("Network", WSAGetLastError())};
            p += k, n -= static_cast<size_t>(k);
        }
    }

    void shake(const std::wstring &host) {
        SCHANNEL_CRED c{};
        c.dwVersion = SCHANNEL_CRED_VERSION;
        c.dwFlags = SCH_CRED_MANUAL_CRED_VALIDATION |  // see trusted()
                     SCH_CRED_NO_DEFAULT_CREDS | SCH_USE_STRONG_CRYPTO;
        wchar_t package[] = UNISP_NAME_W;
        SECURITY_STATUS r = AcquireCredentialsHandleW(nullptr, package, SECPKG_CRED_OUTBOUND, nullptr, &c, nullptr, nullptr, &credentials, nullptr);
        if (r != SEC_E_OK) throw Broken{code("TLS", r)};
        have_credentials = true;
        const ULONG want = ISC_REQ_SEQUENCE_DETECT | ISC_REQ_REPLAY_DETECT | ISC_REQ_CONFIDENTIALITY | ISC_REQ_ALLOCATE_MEMORY | ISC_REQ_STREAM;
        std::wstring name = host;
        bool first = true;
        while (true) {
            SecBuffer in[2] = {{static_cast<ULONG>(raw.size()), SECBUFFER_TOKEN, raw.data()}, {0, SECBUFFER_EMPTY, nullptr}};
            SecBuffer out[1] = {{0, SECBUFFER_TOKEN, nullptr}};
            SecBufferDesc id{SECBUFFER_VERSION, 2, in}, od{SECBUFFER_VERSION, 1, out};
            ULONG got = 0;
            r = InitializeSecurityContextW(&credentials, first ? nullptr : &context, &name[0], want, 0, 0, first ? nullptr : &id, 0, first ? &context : nullptr, &od, &got, nullptr);
            if (r == SEC_E_INCOMPLETE_MESSAGE) {
                more();
                continue;
            }
            if (first && (r == SEC_I_CONTINUE_NEEDED || r == SEC_E_OK)) have_context = true;
            if (out[0].cbBuffer && out[0].pvBuffer) {
                Bytes b(static_cast<uint8_t *>(out[0].pvBuffer), static_cast<uint8_t *>(out[0].pvBuffer) + out[0].cbBuffer);
                FreeContextBuffer(out[0].pvBuffer);
                if (r >= 0) send_all(b.data(), b.size());
            }
            if (r < 0 || r == SEC_I_INCOMPLETE_CREDENTIALS) throw Broken{code("TLS: the certificate or the connection is not safe,", r)};
            if (!first) {
                size_t rest = in[1].BufferType == SECBUFFER_EXTRA ? in[1].cbBuffer : 0;
                raw.erase(raw.begin(), raw.end() - static_cast<std::ptrdiff_t>(rest));
            }
            first = false;
            if (r == SEC_E_OK) break;
            if (raw.empty()) more();
        }
        r = QueryContextAttributesW(&context, SECPKG_ATTR_STREAM_SIZES, &sizes);
        if (r != SEC_E_OK) throw Broken{code("TLS", r)};
        trusted(name);
    }

    // Is the certificate for this name, still good, and from somebody Windows trusts? Nothing is sent before that.
    void trusted(std::wstring &name) {
        PCCERT_CONTEXT c = nullptr;
        SECURITY_STATUS r = QueryContextAttributesW(&context, SECPKG_ATTR_REMOTE_CERT_CONTEXT, &c);
        if (r != SEC_E_OK || !c) throw Broken{code("TLS: no certificate", r)};
        char usage[] = szOID_PKIX_KP_SERVER_AUTH;
        LPSTR usages[] = {usage};
        CERT_CHAIN_PARA want{};
        want.cbSize = sizeof want;
        want.RequestedUsage.dwType = USAGE_MATCH_TYPE_AND;
        want.RequestedUsage.Usage = {1, usages};
        PCCERT_CHAIN_CONTEXT chain = nullptr;
        DWORD error = CERT_E_CHAINING;
        if (CertGetCertificateChain(nullptr, c, nullptr, c->hCertStore, &want, 0, nullptr, &chain)) {
            SSL_EXTRA_CERT_CHAIN_POLICY_PARA ssl{};
            ssl.cbSize = sizeof ssl;
            ssl.dwAuthType = AUTHTYPE_SERVER;
            ssl.pwszServerName = &name[0];
            CERT_CHAIN_POLICY_PARA policy{};
            policy.cbSize = sizeof policy;
            policy.pvExtraPolicyPara = &ssl;
            CERT_CHAIN_POLICY_STATUS status{};
            status.cbSize = sizeof status;
            if (CertVerifyCertificateChainPolicy(CERT_CHAIN_POLICY_SSL, chain, &policy, &status)) error = status.dwError;
            CertFreeCertificateChain(chain);
        }
        CertFreeCertificateContext(c);
        if (error) throw Broken{code("TLS: the certificate of the server is not valid,", static_cast<long>(error))};
    }

    void decrypt() {
        while (true) {
            if (!raw.empty()) {
                SecBuffer b[4] = {{static_cast<ULONG>(raw.size()), SECBUFFER_DATA, raw.data()}, {0, SECBUFFER_EMPTY, nullptr}, {0, SECBUFFER_EMPTY, nullptr}, {0, SECBUFFER_EMPTY, nullptr}};
                SecBufferDesc d{SECBUFFER_VERSION, 4, b};
                SECURITY_STATUS r = DecryptMessage(&context, &d, 0, nullptr);
                if (r == SEC_I_CONTEXT_EXPIRED) throw Broken{"The server closed the connection"};
                if (r != SEC_E_OK && r != SEC_E_INCOMPLETE_MESSAGE) throw Broken{code("TLS", r)};
                if (r == SEC_E_OK) {
                    size_t rest = 0;
                    clear.clear();
                    at = 0;
                    for (auto &x : b) {
                        if (x.BufferType == SECBUFFER_DATA && x.cbBuffer) clear.assign(static_cast<uint8_t *>(x.pvBuffer), static_cast<uint8_t *>(x.pvBuffer) + x.cbBuffer);
                        if (x.BufferType == SECBUFFER_EXTRA) rest = x.cbBuffer;
                    }
                    raw.erase(raw.begin(), raw.end() - static_cast<std::ptrdiff_t>(rest));
                    if (!clear.empty()) return;
                    continue;
                }
            }
            more();
        }
    }

public:
    ~Wire() {
        close();
        if (have_context) DeleteSecurityContext(&context);
        if (have_credentials) FreeCredentialsHandle(&credentials);
        if (s != INVALID_SOCKET) closesocket(s);
    }

    void open(const std::string &host, int port, bool tls) {
        addrinfo hint{}, *list = nullptr;
        hint.ai_family = AF_UNSPEC;
        hint.ai_socktype = SOCK_STREAM;
        if (getaddrinfo(host.c_str(), std::to_string(port).c_str(), &hint, &list) || !list) throw Broken{"DNS: " + host};
        std::string why;
        for (addrinfo *a = list; a && s == INVALID_SOCKET; a = a->ai_next) {
            SOCKET t = socket(a->ai_family, a->ai_socktype, a->ai_protocol);
            if (t == INVALID_SOCKET) continue;
            int size = 256 << 10, yes = 1;
            setsockopt(t, SOL_SOCKET, SO_SNDBUF, reinterpret_cast<char *>(&size), sizeof size);  // a larger one hides for long that nothing goes out
            setsockopt(t, IPPROTO_TCP, TCP_NODELAY, reinterpret_cast<char *>(&yes), sizeof yes);
            u_long on = 1;
            ioctlsocket(t, FIONBIO, &on);
            int r = connect(t, a->ai_addr, static_cast<int>(a->ai_addrlen));
            if (r && WSAGetLastError() == WSAEWOULDBLOCK) {
                fd_set w, e;
                FD_ZERO(&w);
                FD_ZERO(&e);
                FD_SET(t, &w);
                FD_SET(t, &e);
                timeval ten{10, 0};
                r = select(0, nullptr, &w, &e, &ten) == 1 && FD_ISSET(t, &w) ? 0 : -1;
            }
            if (r) closesocket(t), why = "No answer from " + host;
            else s = t;
        }
        freeaddrinfo(list);
        if (s == INVALID_SOCKET) throw Broken{why.empty() ? "No connection" : why};
        secure = tls;
        if (tls) shake(std::wstring(host.begin(), host.end()));
    }
    void listen_for_ever() { patience = 0; }

    void read(uint8_t *to, size_t n) {
        while (n) {
            if (!secure) {
                size_t k = receive(to, n);
                to += k, n -= k;
                continue;
            }
            if (at == clear.size()) decrypt();
            size_t k = std::min(n, clear.size() - at);
            memcpy(to, clear.data() + at, k);
            at += k, to += k, n -= k;
        }
    }

    void write(const Bytes &b) {
        if (!secure) return send_all(b.data(), b.size());
        for (size_t i = 0; i < b.size(); i += sizes.cbMaximumMessage) {
            size_t n = std::min<size_t>(sizes.cbMaximumMessage, b.size() - i);
            Bytes m(sizes.cbHeader + n + sizes.cbTrailer);
            memcpy(m.data() + sizes.cbHeader, b.data() + i, n);
            SecBuffer x[4] = {{sizes.cbHeader, SECBUFFER_STREAM_HEADER, m.data()}, {static_cast<ULONG>(n), SECBUFFER_DATA, m.data() + sizes.cbHeader},
                              {sizes.cbTrailer, SECBUFFER_STREAM_TRAILER, m.data() + sizes.cbHeader + n}, {0, SECBUFFER_EMPTY, nullptr}};
            SecBufferDesc d{SECBUFFER_VERSION, 4, x};
            SECURITY_STATUS r = EncryptMessage(&context, 0, &d, 0);
            if (r != SEC_E_OK) throw Broken{code("TLS", r)};
            send_all(m.data(), x[0].cbBuffer + x[1].cbBuffer + x[2].cbBuffer);
        }
    }

    // Also from another thread: a read or write that waits ends soon with an error.
    void close() { closing = true; }
};

// ---- RTMP -----------------------------------------------------------------------------------------------------------------

struct Amf {
    Bytes b;
    Amf &name(const std::string &s) {
        b.push_back(static_cast<uint8_t>(s.size() >> 8)), b.push_back(static_cast<uint8_t>(s.size()));
        b.insert(b.end(), s.begin(), s.end());
        return *this;
    }
    Amf &text(const std::string &s) { return b.push_back(2), name(s); }
    Amf &number(double d) {
        uint64_t v;
        memcpy(&v, &d, 8);
        b.push_back(0);
        for (int i = 56; i >= 0; i -= 8) b.push_back(static_cast<uint8_t>(v >> i));
        return *this;
    }
    Amf &nothing() { return b.push_back(5), *this; }
    Amf &begin() { return b.push_back(3), *this; }
    Amf &end() { return b.insert(b.end(), {0, 0, 9}), *this; }
};

// The values of an answer, as far as they matter: texts and numbers in order, and the named texts of its objects.
struct Answer {
    std::vector<std::string> texts;
    std::vector<double> numbers;
    std::map<std::string, std::string> named;

    explicit Answer(const Bytes &b) {
        size_t i = 0;
        while (i < b.size()) value(b, i, nullptr, 0);
    }

private:
    static uint32_t number(const Bytes &b, size_t &i, int n) {
        if (i + static_cast<size_t>(n) > b.size()) throw Broken{"RTMP?"};
        uint32_t v = 0;
        while (n--) v = v << 8 | b[i++];
        return v;
    }
    static std::string string(const Bytes &b, size_t &i, int length) {
        size_t n = number(b, i, length);
        if (n > b.size() - i) throw Broken{"RTMP?"};
        std::string s(b.begin() + static_cast<std::ptrdiff_t>(i), b.begin() + static_cast<std::ptrdiff_t>(i + n));
        i += n;
        return s;
    }
    void value(const Bytes &b, size_t &i, const std::string *name, int depth) {
        if (depth > 8) throw Broken{"RTMP?"};
        uint32_t kind = number(b, i, 1);
        if (kind == 0) {
            uint64_t v = static_cast<uint64_t>(number(b, i, 4)) << 32;
            v |= number(b, i, 4);
            double d;
            memcpy(&d, &v, 8);
            if (!name) numbers.push_back(d);
        } else if (kind == 1) {
            number(b, i, 1);
        } else if (kind == 2 || kind == 12) {
            std::string s = string(b, i, kind == 2 ? 2 : 4);
            if (name) named[*name] = s;
            else texts.push_back(s);
        } else if (kind == 3 || kind == 8) {
            if (kind == 8) number(b, i, 4);
            while (true) {
                std::string n = string(b, i, 2);
                if (n.empty() && i < b.size() && b[i] == 9) return void(i++);
                value(b, i, &n, depth + 1);
            }
        } else if (kind != 5 && kind != 6) {
            throw Broken{"RTMP?"};
        }
    }
};

struct Address {
    bool secure = false;
    std::string host, app;
    int port = 0;
    // False when it is not like rtmps://server/app
    bool read(std::string u) {
        while (!u.empty() && isspace(static_cast<unsigned char>(u.back()))) u.pop_back();
        while (!u.empty() && isspace(static_cast<unsigned char>(u.front()))) u.erase(0, 1);
        size_t i = u.find("://");
        if (i == std::string::npos) return false;
        std::string kind = u.substr(0, i);
        for (char &c : kind) c = static_cast<char>(tolower(c));
        if (kind != "rtmp" && kind != "rtmps") return false;
        secure = kind == "rtmps";
        u = u.substr(i + 3);
        size_t slash = u.find('/');
        if (slash == std::string::npos) return false;
        host = u.substr(0, slash);
        app = u.substr(slash + 1);
        while (!app.empty() && app.back() == '/') app.pop_back();
        port = secure ? 443 : 1935;
        size_t colon = host.find(':');
        if (colon != std::string::npos) port = atoi(host.c_str() + colon + 1), host.resize(colon);
        if (host.empty() || app.empty() || port < 1 || port > 65535) return false;
        for (char c : host) if (!isalnum(static_cast<unsigned char>(c)) && c != '.' && c != '-') return false;
        return true;
    }
    std::string text() const { return (secure ? "rtmps://" : "rtmp://") + host + ":" + std::to_string(port) + "/" + app; }
};

enum { AUDIO = 8, VIDEO = 9, DATA = 18, COMMAND = 20 };

class Rtmp {
    static const size_t CHUNK = 4096;
    struct Part { size_t size = 0; int type = 0; bool extended = false; Bytes body; };
    Address to;
    std::string key;
    Wire wire;
    std::map<int, Part> parts;
    size_t read_chunk = 128;
    uint32_t stream = 0;
    std::mutex writing, why_lock;
    std::string why;
    std::atomic<bool> broken{false};
    std::thread listener;

    static void big(Bytes &b, uint32_t v, int bytes) {
        for (int i = bytes * 8 - 8; i >= 0; i -= 8) b.push_back(static_cast<uint8_t>(v >> i));
    }
    uint32_t number(int bytes) {
        uint8_t b[4];
        wire.read(b, static_cast<size_t>(bytes));
        uint32_t v = 0;
        for (int i = 0; i < bytes; i++) v = v << 8 | b[i];
        return v;
    }

    void message(int channel, int type, uint32_t time, uint32_t id, const Bytes &body) {
        Bytes b;
        b.reserve(body.size() + body.size() / CHUNK * 5 + 20);
        bool extended = time >= 0xFFFFFF;  // after 4.6 hours
        b.push_back(static_cast<uint8_t>(channel));
        big(b, extended ? 0xFFFFFF : time, 3);
        big(b, static_cast<uint32_t>(body.size()), 3);
        b.push_back(static_cast<uint8_t>(type));
        for (int i = 0; i < 32; i += 8) b.push_back(static_cast<uint8_t>(id >> i));
        if (extended) big(b, time, 4);
        for (size_t i = 0; i < body.size(); i += CHUNK) {
            if (i) {
                b.push_back(static_cast<uint8_t>(0xC0 | channel));
                if (extended) big(b, time, 4);
            }
            b.insert(b.end(), body.begin() + static_cast<std::ptrdiff_t>(i), body.begin() + static_cast<std::ptrdiff_t>(std::min(i + CHUNK, body.size())));
        }
        std::lock_guard<std::mutex> l(writing);
        wire.write(b);
    }

    Part next() {
        while (true) {
            uint32_t first = number(1);
            int form = static_cast<int>(first >> 6), channel = static_cast<int>(first & 63);
            if (channel == 0) channel = 64 + static_cast<int>(number(1));
            else if (channel == 1) channel = 64 + static_cast<int>(number(1)), channel += 256 * static_cast<int>(number(1));
            Part &p = parts[channel];
            if (form < 3) {
                p.extended = number(3) == 0xFFFFFF;
                if (form < 2) p.size = number(3), p.type = static_cast<int>(number(1));
                if (form == 0) number(4);
            }
            if (p.extended) number(4);
            if (p.size > 1 << 20 || p.body.size() > p.size) throw Broken{"RTMP?"};
            size_t old = p.body.size(), n = std::min(read_chunk, p.size - old);
            p.body.resize(old + n);
            wire.read(p.body.data() + old, n);
            if (p.body.size() >= p.size) {
                Part done = p;
                p.body.clear();
                return done;
            }
        }
    }

    std::string reason(Answer &a) {
        std::string s = !a.named["description"].empty() ? a.named["description"] : a.named["code"];
        // Some servers repeat the key in their answer; it must not come on the screen.
        for (size_t i; !key.empty() && (i = s.find(key)) != std::string::npos;) s.replace(i, key.size(), "***");
        return s.empty() ? "?" : s;
    }

    // Answers what the protocol wants to have answered.
    bool handle(const Part &p, const std::string &wanted, double number_wanted, Answer *result) {
        const Bytes &b = p.body;
        if (p.type == 1 && b.size() >= 4) {
            read_chunk = std::max<size_t>(1, (b[0] & 0x7Fu) << 24 | b[1] << 16 | b[2] << 8 | b[3]);
        } else if (p.type == 4 && b.size() >= 6 && b[0] == 0 && b[1] == 6) {
            Bytes pong = b;
            pong[1] = 7;
            message(2, 4, 0, 0, pong);
        } else if (p.type == COMMAND) {
            Answer a(b);
            std::string name = a.texts.empty() ? "" : a.texts[0];
            if (name == "_error" || (name == "onStatus" && a.named["level"] == "error")) throw Broken{reason(a), true};
            if (name == wanted && (number_wanted < 0 || (!a.numbers.empty() && a.numbers[0] == number_wanted))) {
                if (result) *result = a;
                return true;
            }
        }
        return false;
    }
    Answer await(const std::string &name, double number_wanted) {
        Answer a{Bytes()};
        while (!handle(next(), name, number_wanted, &a)) {}
        return a;
    }

public:
    Rtmp(const Address &a, const std::string &key) : to(a), key(key) {}
    ~Rtmp() {
        wire.close();
        if (listener.joinable()) listener.join();
    }
    void close() { wire.close(); }

    // Connects and asks to publish; returns when the server wants the video.
    void open() {
        wire.open(to.host, to.port, to.secure);
        Bytes c(1537), s(1536);
        for (size_t i = 9; i < c.size(); i++) c[i] = static_cast<uint8_t>(rand());
        c[0] = 3;
        wire.write(c);
        if (number(1) != 3) throw Broken{"RTMP?"};
        wire.read(s.data(), s.size());
        wire.write(s);
        wire.read(s.data(), s.size());
        Bytes size;
        big(size, CHUNK, 4);
        message(2, 1, 0, 0, size);
        message(3, COMMAND, 0, 0, Amf().text("connect").number(1).begin().name("app").text(to.app).name("type").text("nonprivate").name("flashVer")
                .text("FMLE/3.0 (compatible; NEX Studio)").name("tcUrl").text(to.text()).end().b);
        await("_result", 1);
        message(3, COMMAND, 0, 0, Amf().text("releaseStream").number(2).nothing().text(key).b);
        message(3, COMMAND, 0, 0, Amf().text("FCPublish").number(3).nothing().text(key).b);
        message(3, COMMAND, 0, 0, Amf().text("createStream").number(4).nothing().b);
        Answer a = await("_result", 4);
        stream = a.numbers.size() > 1 ? static_cast<uint32_t>(a.numbers[1]) : 1;
        message(3, COMMAND, 0, stream, Amf().text("publish").number(5).nothing().text(key).text("live").b);
        await("onStatus", -1);
        wire.listen_for_ever();
        listener = std::thread([this] {
            try {
                while (true) handle(next(), "", -1, nullptr);
            } catch (const Broken &b) {
                {
                    std::lock_guard<std::mutex> l(why_lock);
                    why = b.why;
                }
                broken = true;
                wire.close();
            }
        });
    }

    void send(int type, uint32_t ms, const Bytes &body) {
        if (broken) {
            std::lock_guard<std::mutex> l(why_lock);
            throw Broken{why};
        }
        message(type == VIDEO ? 6 : 4, type, ms, stream, body);
    }

    // Says goodbye, so that the server ends the stream at once.
    void end() {
        try {
            message(3, COMMAND, 0, 0, Amf().text("FCUnpublish").number(6).nothing().text(key).b);
            message(3, COMMAND, 0, 0, Amf().text("deleteStream").number(7).nothing().number(stream).b);
            Sleep(100);
        } catch (const Broken &) {
            // it is over anyway
        }
    }
};

// ---- The stream -----------------------------------------------------------------------------------------------------------

enum State { CONNECTING, ON, AGAIN, FAILED };

class Live {
    using Clock = std::chrono::steady_clock;
    struct Item { int type = 0; long long ms = 0; bool key = false; Bytes body; };
    static const size_t MOST = 4 << 20;  // bytes that may wait; more means that the network is too slow
    Address to;
    std::string key;
    std::thread thread;
    std::mutex lock;  // for the values up to the empty line
    std::condition_variable wake;
    std::deque<Item> queue, pictures, sounds;
    size_t waiting = 0;
    long long last_ms = 0;  // the time never goes back, however late an encoder is
    bool need_key = true, stop = false, over = false;
    std::string why;
    Rtmp *now = nullptr;

    Bytes video_head, audio_head, about;

    // Where the next 0 0 1 begins.
    static size_t mark(const uint8_t *b, size_t n, size_t i) {
        for (; i + 2 < n; i++) if (!b[i] && !b[i + 1] && b[i + 2] == 1) return i;
        return n;
    }

    void add(int type, long long ms, bool key_picture, Bytes &&body) {
        std::lock_guard<std::mutex> l(lock);
        (type == VIDEO ? pictures : sounds).push_back({type, ms, key_picture, std::move(body)});
        while (true) {
            // Sound and pictures leave their encoders with different delays; the server gets them sorted by time.
            auto old = [](std::deque<Item> &d) { return !d.empty() && d.back().ms - d.front().ms > 3000; };
            std::deque<Item> *from = !pictures.empty() && !sounds.empty() ? pictures.front().ms < sounds.front().ms ? &pictures : &sounds
                                   : old(pictures) ? &pictures : old(sounds) ? &sounds : nullptr;
            if (!from) return;
            Item i = std::move(from->front());
            from->pop_front();
            i.ms = last_ms = std::max(last_ms, i.ms);
            put(std::move(i));
        }
    }

    void put(Item &&i) {
        if (stop || state != ON) return;  // a live stream goes on with the present, not with the past
        if (waiting > MOST) {
            dropped += static_cast<int>(queue.size());
            queue.clear();
            waiting = 0;
            need_key = want_key = true;
        }
        if (i.key) need_key = false;
        if (need_key) return;
        waiting += i.body.size();
        queue.push_back(std::move(i));
        wake.notify_all();
    }

    void run() {
        Clock::time_point lost = Clock::now();
        auto pause = std::chrono::milliseconds(1000);
        bool once = false;
        while (true) {
            Rtmp r(to, key);
            try {
                {
                    std::lock_guard<std::mutex> l(lock);
                    if (stop) break;
                    now = &r;
                }
                r.open();
                once = true;
                {
                    std::lock_guard<std::mutex> l(lock);
                    queue.clear();
                    waiting = 0;
                    need_key = want_key = true;
                    state = ON;
                }
                r.send(DATA, 0, about);
                r.send(VIDEO, 0, video_head);
                r.send(AUDIO, 0, audio_head);
                long long base = -1;
                while (true) {
                    Item i;
                    {
                        std::unique_lock<std::mutex> l(lock);
                        wake.wait(l, [&] { return !queue.empty() || stop; });
                        if (queue.empty()) break;  // stopped, and everything is sent
                        i = std::move(queue.front());
                        queue.pop_front();
                        waiting -= i.body.size();
                    }
                    if (base < 0) base = i.ms;
                    r.send(i.type, static_cast<uint32_t>(std::max(0LL, i.ms - base)), i.body);
                    sent += static_cast<long long>(i.body.size());
                    lost = Clock::now();
                    pause = std::chrono::milliseconds(1000);
                }
                r.end();
                std::lock_guard<std::mutex> l(lock);
                now = nullptr;
                break;
            } catch (const Broken &b) {
                std::unique_lock<std::mutex> l(lock);
                now = nullptr;
                if (stop) break;
                why = b.why;
                // Before the first success a mistake is likely, so say it at once. Later the server may still hold the old connection.
                if (!once || Clock::now() - lost > std::chrono::seconds(120)) {
                    state = FAILED;
                    break;
                }
                state = AGAIN;
                wake.wait_for(l, pause, [&] { return stop; });
                pause = std::min(pause * 2, std::chrono::milliseconds(15000));
                if (stop) break;
            }
        }
        std::lock_guard<std::mutex> l(lock);
        over = true;
        wake.notify_all();
    }

public:
    std::atomic<int> state{CONNECTING}, dropped{0};
    std::atomic<long long> sent{0};
    std::atomic<bool> want_key{true};  // the encoder makes a whole picture next; a stream can only begin with one
    bool started = false;

    Live(const Address &a, const std::string &key) : to(a), key(key) {}
    ~Live() { finish(); }

    std::string reason() {
        std::lock_guard<std::mutex> l(lock);
        return why;
    }

    // One picture as the encoder gives it: parts that begin with 0 0 1. The first whole picture brings the head along.
    void picture(const uint8_t *b, size_t n, long long ms, bool key_picture, int w, int h, int fps) {
        Bytes out{static_cast<uint8_t>(key_picture ? 0x17 : 0x27), 1, 0, 0, 0}, sps, pps;
        for (size_t begin = mark(b, n, 0); begin < n;) {
            size_t from = begin + 3, to_ = mark(b, n, from), end = to_;
            while (to_ < n && end > from && !b[end - 1]) end--;  // the first 0 of 0 0 0 1 belongs to the mark
            size_t size = end - from;
            int kind = size ? b[from] & 31 : 0;
            if (kind == 7) sps.assign(b + from, b + end);
            else if (kind == 8) pps.assign(b + from, b + end);
            else if (kind && kind != 9) {
                for (int i = 24; i >= 0; i -= 8) out.push_back(static_cast<uint8_t>(size >> i));
                out.insert(out.end(), b + from, b + end);
            }
            begin = to_;
        }
        if (!started) {
            if (sps.size() < 4 || pps.empty()) return;
            video_head = {0x17, 0, 0, 0, 0, 1, sps[1], sps[2], sps[3], 0xFF, 0xE1, static_cast<uint8_t>(sps.size() >> 8), static_cast<uint8_t>(sps.size())};
            video_head.insert(video_head.end(), sps.begin(), sps.end());
            video_head.insert(video_head.end(), {1, static_cast<uint8_t>(pps.size() >> 8), static_cast<uint8_t>(pps.size())});
            video_head.insert(video_head.end(), pps.begin(), pps.end());
            audio_head = {0xAF, 0, 0x11, 0x90};  // AAC-LC, 48000, stereo
            about = Amf().text("@setDataFrame").text("onMetaData").begin().name("width").number(w).name("height").number(h).name("framerate").number(fps)
                        .name("videocodecid").number(7).name("audiocodecid").number(10).name("encoder").text("NEX Studio").end().b;
            started = true;
            thread = std::thread([this] { run(); });
        }
        add(VIDEO, ms, key_picture, std::move(out));
    }

    void sound(const uint8_t *b, size_t n, long long ms) {
        Bytes out{0xAF, 1};
        out.insert(out.end(), b, b + n);
        if (started) add(AUDIO, ms, false, std::move(out));
    }

    // Sends what waits, but not longer than some seconds.
    void finish() {
        if (!thread.joinable()) return;
        {
            std::unique_lock<std::mutex> l(lock);
            stop = true;
            wake.notify_all();
            if (!wake.wait_for(l, std::chrono::milliseconds(2500), [&] { return over; }) && now) now->close();
        }
        thread.join();
    }
};

struct Network {  // Windows wants to be told before the first use
    Network() {
        WSADATA d;
        WSAStartup(MAKEWORD(2, 2), &d);
    }
};

}  // namespace live
