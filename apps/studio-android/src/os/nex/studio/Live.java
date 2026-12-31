package os.nex.studio;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.ArrayDeque;
import java.util.Deque;

/** Sends the encoded video to a server while it is made, and connects again when the network fails. Knows nothing of Android. */
class Live {
    static final int CONNECTING = 0, ON = 1, AGAIN = 2, FAILED = 3;
    private static final long PATIENCE = 120000;  // after so many milliseconds without a connection it gives up
    private static final int MOST = 4 << 20;  // bytes that may wait; more means that the network is too slow

    private static class Item {
        int type;
        long time;
        boolean key;
        byte[] body;
    }

    volatile int state = CONNECTING;
    volatile String reason = "";
    volatile long sent;
    volatile int dropped;
    private final String url, key;
    private final Runnable wantKey;
    private final Thread thread = new Thread(this::run, "live");
    private final Deque<Item> queue = new ArrayDeque<>();  // guarded by itself, as the values below
    private long last;  // the time never goes back, however late an encoder is
    private final Deque<Item> pictures = new ArrayDeque<>(), sounds = new ArrayDeque<>();
    private int waiting;
    private boolean needKey = true, stop;
    private byte[] videoHead, audioHead, about;
    private volatile Rtmp rtmp;
    private volatile long writing;

    /** wantKey asks the encoder for a whole picture; a stream can only begin with one. */
    Live(String url, String key, Runnable wantKey) throws IOException {
        this.url = url;
        this.key = key;
        this.wantKey = wantKey;
        new Rtmp(url, key);  // complains about a wrong address before anything starts
    }

    void start(byte[] sps, byte[] pps, byte[] sound, int w, int h, int fps) {
        sps = bare(sps);
        pps = bare(pps);
        ByteArrayOutputStream v = new ByteArrayOutputStream();
        for (int i : new int[] {0x17, 0, 0, 0, 0, 1, sps[1], sps[2], sps[3], 0xFF, 0xE1, sps.length >> 8, sps.length}) v.write(i);
        v.write(sps, 0, sps.length);
        for (int i : new int[] {1, pps.length >> 8, pps.length}) v.write(i);
        v.write(pps, 0, pps.length);
        videoHead = v.toByteArray();
        ByteArrayOutputStream a = new ByteArrayOutputStream();
        a.write(0xAF);
        a.write(0);
        a.write(sound, 0, sound.length);
        audioHead = a.toByteArray();
        about = new Rtmp.Amf().text("@setDataFrame").text("onMetaData").begin().name("width").number(w).name("height").number(h).name("framerate").number(fps)
                .name("videocodecid").number(7).name("audiocodecid").number(10).name("encoder").text("NEX Studio").end().bytes();
        thread.start();
    }

    /** One picture as the encoder gives it: parts that begin with 0 0 0 1. Time in microseconds. */
    void picture(ByteBuffer data, long time, boolean key) {
        byte[] b = new byte[data.remaining()];
        data.get(b);
        ByteArrayOutputStream o = new ByteArrayOutputStream(b.length + 16);
        for (int i : new int[] {key ? 0x17 : 0x27, 1, 0, 0, 0}) o.write(i);
        int begin = next(b, 0);
        while (begin < b.length) {
            int from = begin + 3, to = next(b, from), end = to;
            while (to < b.length && end > from && b[end - 1] == 0) end--;  // the first 0 of 0 0 0 1 belongs to the mark
            int n = end - from, kind = n > 0 ? b[from] & 31 : 0;
            if (n > 0 && kind != 7 && kind != 8 && kind != 9) {  // these are in the head already
                for (int i = 24; i >= 0; i -= 8) o.write(n >> i);
                o.write(b, from, n);
            }
            begin = to;
        }
        add(Rtmp.VIDEO, time / 1000, key, o.toByteArray());
    }

    void sound(ByteBuffer data, long time) {
        byte[] b = new byte[data.remaining() + 2];
        b[0] = (byte) 0xAF;
        b[1] = 1;
        data.get(b, 2, b.length - 2);
        add(Rtmp.AUDIO, time / 1000, false, b);
    }

    /** Where the next 0 0 1 begins. */
    private static int next(byte[] b, int i) {
        for (; i + 2 < b.length; i++) if (b[i] == 0 && b[i + 1] == 0 && b[i + 2] == 1) return i;
        return b.length;
    }

    private static byte[] bare(byte[] b) {
        int i = next(b, 0);
        return i + 3 < b.length ? java.util.Arrays.copyOfRange(b, i + 3, b.length) : b;
    }

    private void add(int type, long time, boolean key, byte[] body) {
        long since = writing;
        if (since > 0 && System.nanoTime() - since > 10000000000L) rtmp.close();  // nothing goes out any more: connect again
        Item one = new Item();
        one.type = type;
        one.time = time;
        one.key = key;
        one.body = body;
        boolean ask = false;
        synchronized (queue) {
            (type == Rtmp.VIDEO ? pictures : sounds).add(one);
            for (Item i; (i = inOrder()) != null;) {
                i.time = last = Math.max(last, i.time);
                ask |= put(i);
            }
        }
        if (ask) wantKey.run();
    }

    /** Sound and pictures leave their encoders with different delays; the server gets them sorted by time. */
    private Item inOrder() {
        if (!pictures.isEmpty() && !sounds.isEmpty()) return (pictures.peek().time < sounds.peek().time ? pictures : sounds).poll();
        for (Deque<Item> d : java.util.Arrays.asList(pictures, sounds)) if (!d.isEmpty() && d.peekLast().time - d.peek().time > 3000) return d.poll();
        return null;
    }

    /** Says whether a whole picture is needed. */
    private boolean put(Item i) {
        if (stop || state != ON) return false;  // a live stream goes on with the present, not with the past
        boolean ask = false;
        if (waiting > MOST) {
            dropped += queue.size();
            queue.clear();
            waiting = 0;
            needKey = ask = true;
        }
        if (i.key) needKey = false;
        if (!needKey) {
            queue.add(i);
            waiting += i.body.length;
            queue.notifyAll();
        }
        return ask;
    }

    private void run() {
        long lost = System.nanoTime();
        int pause = 1000;
        boolean once = false;
        while (true) {
            try {
                Rtmp r = rtmp = new Rtmp(url, key);
                r.open();
                once = true;
                long base = -1;
                synchronized (queue) {
                    if (stop) {
                        r.end();
                        return;
                    }
                    queue.clear();
                    waiting = 0;
                    needKey = true;
                    state = ON;
                }
                wantKey.run();
                r.send(Rtmp.DATA, 0, about);
                r.send(Rtmp.VIDEO, 0, videoHead);
                r.send(Rtmp.AUDIO, 0, audioHead);
                while (true) {
                    Item i;
                    synchronized (queue) {
                        while (queue.isEmpty() && !stop) queue.wait();
                        i = queue.poll();
                        if (i == null) break;  // stopped, and everything is sent
                        waiting -= i.body.length;
                    }
                    if (base < 0) base = i.time;
                    writing = System.nanoTime();
                    r.send(i.type, Math.max(0, i.time - base), i.body);
                    writing = 0;
                    sent += i.body.length;
                    lost = System.nanoTime();
                    pause = 1000;
                }
                r.end();
                return;
            } catch (IOException | InterruptedException e) {
                writing = 0;
                rtmp.close();
                synchronized (queue) {
                    if (stop) return;
                    reason = e instanceof javax.net.ssl.SSLException ? "TLS: " + e.getMessage() : e instanceof java.net.UnknownHostException ? "DNS: " + e.getMessage() : e.getMessage() == null ? "RTMP" : e.getMessage();
                    // Before the first success a mistake is likely, so say it at once. Later the server may still hold the old connection.
                    if (!once || (System.nanoTime() - lost) / 1000000 > PATIENCE) {
                        state = FAILED;
                        return;
                    }
                    state = AGAIN;
                    try {
                        queue.wait(pause);
                    } catch (InterruptedException e2) {
                        return;
                    }
                    pause = Math.min(pause * 2, 15000);
                    if (stop) return;
                }
            }
        }
    }

    /** Sends what waits, but not longer than some seconds. */
    void finish() {
        synchronized (queue) {
            stop = true;
            queue.notifyAll();
        }
        try {
            thread.join(2500);
            Rtmp r = rtmp;
            if (thread.isAlive() && r != null) r.close();
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }
}
