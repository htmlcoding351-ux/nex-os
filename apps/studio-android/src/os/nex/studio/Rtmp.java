package os.nex.studio;

import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.URI;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Map;
import java.util.Random;
import javax.net.ssl.SSLParameters;
import javax.net.ssl.SSLSocket;
import javax.net.ssl.SSLSocketFactory;

/** One connection that sends a live stream: RTMP, or RTMPS, which is the same inside TLS. Knows nothing of Android. */
class Rtmp {
    static final int AUDIO = 8, VIDEO = 9, DATA = 18;
    private static final int COMMAND = 20, CHUNK = 4096;

    /** The server answered, and said no: another try does not help. */
    static class Refused extends IOException {
        private static final long serialVersionUID = 1;

        Refused(String why) {
            super(why);
        }
    }

    private final String url, key, host, app;
    private final int port;
    private final boolean secure;
    private Socket plain;
    private DataInputStream in;
    private OutputStream out;
    private int readChunk = 128, stream;
    private final Map<Integer, Part> parts = new HashMap<>();
    private volatile IOException broken;

    /** A message of the server that is not complete yet. */
    private static class Part {
        int size, type;
        boolean extended;
        ByteArrayOutputStream body = new ByteArrayOutputStream();
    }

    Rtmp(String url, String key) throws IOException {
        try {
            URI u = new URI(url.trim());
            secure = "rtmps".equalsIgnoreCase(u.getScheme());
            if (!secure && !"rtmp".equalsIgnoreCase(u.getScheme())) throw new IOException("rtmp:// , rtmps://");
            host = u.getHost();
            port = u.getPort() > 0 ? u.getPort() : secure ? 443 : 1935;
            String path = u.getRawPath() == null ? "" : u.getRawPath();
            while (path.startsWith("/")) path = path.substring(1);
            while (path.endsWith("/")) path = path.substring(0, path.length() - 1);
            if (host == null || path.isEmpty()) throw new IOException("rtmp://server/app");
            app = u.getRawQuery() == null ? path : path + "?" + u.getRawQuery();
            this.url = (secure ? "rtmps://" : "rtmp://") + host + ":" + port + "/" + app;
            this.key = key;
        } catch (java.net.URISyntaxException e) {
            throw new IOException("rtmp://server/app");
        }
    }

    /** Connects and asks to publish; returns when the server wants the video. */
    void open() throws IOException {
        plain = new Socket();
        try {
            plain.setSendBufferSize(256 << 10);  // a larger one would hide for a long time that nothing goes out
            plain.connect(new InetSocketAddress(host, port), 10000);
            plain.setSoTimeout(10000);
            plain.setTcpNoDelay(true);
            Socket s = plain;
            if (secure) {
                SSLSocket t = (SSLSocket) ((SSLSocketFactory) SSLSocketFactory.getDefault()).createSocket(plain, host, port, true);
                SSLParameters p = t.getSSLParameters();
                p.setEndpointIdentificationAlgorithm("HTTPS");  // without this Java does not compare the name in the certificate
                t.setSSLParameters(p);
                t.startHandshake();
                s = t;
            }
            in = new DataInputStream(new java.io.BufferedInputStream(s.getInputStream()));
            out = s.getOutputStream();
            handshake();
            message(2, 1, 0, 0, ByteBuffer.allocate(4).putInt(CHUNK).array());
            Amf c = new Amf().text("connect").number(1).begin().name("app").text(app).name("type").text("nonprivate").name("flashVer").text("FMLE/3.0 (compatible; NEX Studio)")
                    .name("tcUrl").text(url).end();
            message(3, COMMAND, 0, 0, c.bytes());
            await("_result", 1);
            message(3, COMMAND, 0, 0, new Amf().text("releaseStream").number(2).nothing().text(key).bytes());
            message(3, COMMAND, 0, 0, new Amf().text("FCPublish").number(3).nothing().text(key).bytes());
            message(3, COMMAND, 0, 0, new Amf().text("createStream").number(4).nothing().bytes());
            Object[] answer = await("_result", 4);
            stream = answer.length > 3 && answer[3] instanceof Double ? ((Double) answer[3]).intValue() : 1;
            message(3, COMMAND, 0, stream, new Amf().text("publish").number(5).nothing().text(key).text("live").bytes());
            await("onStatus", -1);
            plain.setSoTimeout(0);
            Thread t = new Thread(this::listen, "rtmp");
            t.setDaemon(true);
            t.start();
        } catch (IOException e) {
            close();
            throw e;
        }
    }

    /** Sends sound, a picture or data; time in milliseconds. */
    void send(int type, long time, byte[] body) throws IOException {
        if (broken != null) throw broken;
        message(type == VIDEO ? 6 : 4, type, time, stream, body);
    }

    /** Says goodbye, so that the server ends the stream at once. */
    void end() {
        try {
            message(3, COMMAND, 0, 0, new Amf().text("FCUnpublish").number(6).nothing().text(key).bytes());
            message(3, COMMAND, 0, 0, new Amf().text("deleteStream").number(7).nothing().number(stream).bytes());
        } catch (IOException e) {
            // it is over anyway
        }
        close();
    }

    /** Also from another thread, to free a write that hangs: so only the inner socket, TLS would wait for that write. */
    void close() {
        try {
            if (plain != null) plain.close();
        } catch (IOException e) {
            // it is over anyway
        }
    }

    private void handshake() throws IOException {
        byte[] c = new byte[1537], s = new byte[1536];
        new Random().nextBytes(c);
        c[0] = 3;
        for (int i = 1; i < 9; i++) c[i] = 0;
        out.write(c);
        out.flush();
        if (in.readUnsignedByte() != 3) throw new IOException("RTMP?");
        in.readFully(s);
        out.write(s);
        out.flush();
        in.readFully(s);
    }

    private synchronized void message(int channel, int type, long time, int id, byte[] body) throws IOException {
        ByteArrayOutputStream b = new ByteArrayOutputStream(body.length + body.length / CHUNK * 5 + 20);
        int t = (int) time;
        boolean extended = time >= 0xFFFFFF;  // after 4.6 hours
        int shown = extended ? 0xFFFFFF : t;
        b.write(channel);
        b.write(shown >> 16);
        b.write(shown >> 8);
        b.write(shown);
        b.write(body.length >> 16);
        b.write(body.length >> 8);
        b.write(body.length);
        b.write(type);
        for (int i = 0; i < 32; i += 8) b.write(id >> i);
        byte[] more = ByteBuffer.allocate(4).putInt(t).array();
        if (extended) b.write(more, 0, 4);
        int size = type == 1 ? body.length : CHUNK;  // the message that sets the size is itself shorter than any size
        for (int i = 0; i < body.length; i += size) {
            if (i > 0) {
                b.write(0xC0 | channel);
                if (extended) b.write(more, 0, 4);
            }
            b.write(body, i, Math.min(size, body.length - i));
        }
        out.write(b.toByteArray());
        out.flush();
    }

    private void listen() {
        try {
            while (true) handle(read());
        } catch (IOException | RuntimeException e) {
            broken = e instanceof IOException ? (IOException) e : new IOException("RTMP?", e);
            close();
        }
    }

    private Object[] await(String name, int number) throws IOException {
        while (true) {
            Object[] a = handle(read());
            if (a == null || a.length < 2) continue;
            if ("_error".equals(a[0])) throw new Refused(reason(a));
            if (name.equals(a[0]) && (number < 0 || Double.valueOf(number).equals(a[1]))) return a;
        }
    }

    private String reason(Object[] a) {
        for (Object o : a) {
            if (!(o instanceof Map)) continue;
            Map<?, ?> m = (Map<?, ?>) o;
            Object text = m.get("description") != null ? m.get("description") : m.get("code");
            // Some servers repeat the key in their answer; it must not come on the screen.
            if (text != null) return key.isEmpty() ? String.valueOf(text) : String.valueOf(text).replace(key, "***");
        }
        return "?";
    }

    /** Answers what the protocol wants to have answered. Returns the values of a command. */
    private Object[] handle(Part p) throws IOException {
        byte[] b = p.body.toByteArray();
        if (p.type == 1 && b.length >= 4) {
            readChunk = Math.max(1, ByteBuffer.wrap(b).getInt() & 0x7FFFFFFF);
        } else if (p.type == 4 && b.length >= 6 && b[0] == 0 && b[1] == 6) {
            b[1] = 7;
            message(2, 4, 0, 0, b);
        } else if (p.type == COMMAND) {
            Object[] a = new Amf(b).all();
            for (Object o : a) {
                if (a.length > 0 && "onStatus".equals(a[0]) && o instanceof Map && "error".equals(((Map<?, ?>) o).get("level"))) throw new Refused(reason(a));
            }
            return a;
        }
        return null;
    }

    private Part read() throws IOException {
        while (true) {
            int first = in.readUnsignedByte(), form = first >> 6, channel = first & 63;
            if (channel == 0) channel = 64 + in.readUnsignedByte();
            else if (channel == 1) channel = 64 + in.readUnsignedByte() + 256 * in.readUnsignedByte();
            Part p = parts.get(channel);
            if (p == null) parts.put(channel, p = new Part());
            if (form < 3) {
                int time = in.readUnsignedByte() << 16 | in.readUnsignedShort();
                p.extended = time == 0xFFFFFF;
                if (form < 2) {
                    p.size = in.readUnsignedByte() << 16 | in.readUnsignedShort();
                    p.type = in.readUnsignedByte();
                }
                if (form == 0) in.readInt();
            }
            if (p.extended) in.readInt();
            if (p.size > 1 << 20) throw new IOException("RTMP?");
            byte[] b = new byte[Math.min(readChunk, p.size - p.body.size())];
            in.readFully(b);
            p.body.write(b, 0, b.length);
            if (p.body.size() >= p.size) {
                Part done = new Part();
                done.type = p.type;
                done.body = p.body;
                p.body = new ByteArrayOutputStream();
                return done;
            }
        }
    }

    /** The format of commands: AMF0. */
    static class Amf {
        private final ByteArrayOutputStream to = new ByteArrayOutputStream();
        private ByteBuffer from;

        Amf() {
        }

        Amf(byte[] b) {
            from = ByteBuffer.wrap(b);
        }

        byte[] bytes() {
            return to.toByteArray();
        }

        Amf name(String s) {
            byte[] b = s.getBytes(StandardCharsets.UTF_8);
            to.write(b.length >> 8);
            to.write(b.length);
            to.write(b, 0, b.length);
            return this;
        }

        Amf text(String s) {
            to.write(2);
            return name(s);
        }

        Amf number(double d) {
            to.write(0);
            to.write(ByteBuffer.allocate(8).putDouble(d).array(), 0, 8);
            return this;
        }

        Amf nothing() {
            to.write(5);
            return this;
        }

        Amf begin() {
            to.write(3);
            return this;
        }

        Amf end() {
            to.write(0);
            to.write(0);
            to.write(9);
            return this;
        }

        Object[] all() {
            java.util.List<Object> l = new java.util.ArrayList<>();
            while (from.hasRemaining()) l.add(value());
            return l.toArray();
        }

        private String string(int n) {
            byte[] b = new byte[n];
            from.get(b);
            return new String(b, StandardCharsets.UTF_8);
        }

        private Object value() {
            int kind = from.get();
            switch (kind) {
                case 0: return from.getDouble();
                case 1: return from.get() != 0;
                case 2: return string(from.getShort() & 0xFFFF);
                case 5: case 6: return null;
                case 12: return string(from.getInt());
                case 3: case 8: {
                    if (kind == 8) from.getInt();
                    Map<String, Object> m = new HashMap<>();
                    while (true) {
                        String name = string(from.getShort() & 0xFFFF);
                        if (name.isEmpty() && from.get(from.position()) == 9) {
                            from.get();
                            return m;
                        }
                        m.put(name, value());
                    }
                }
                default: throw new IllegalStateException("AMF " + kind);
            }
        }
    }
}
