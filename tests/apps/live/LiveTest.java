package os.nex.studio;

import java.nio.ByteBuffer;
import java.nio.file.Files;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.List;

/** Sends H.264 and AAC files as a live stream, in the time of a clock: LiveTest URL KEY VIDEO.h264 AUDIO.aac FPS SECONDS */
public class LiveTest {
    static List<byte[]> pictures(byte[] b) {
        // One picture per access unit; the file has an access unit delimiter before each.
        List<byte[]> l = new ArrayList<>();
        int from = -1;
        for (int i = 0; i + 4 < b.length; i++) {
            if (b[i] == 0 && b[i + 1] == 0 && b[i + 2] == 0 && b[i + 3] == 1 && (b[i + 4] & 31) == 9) {
                if (from >= 0) l.add(java.util.Arrays.copyOfRange(b, from, i));
                from = i;
            }
        }
        l.add(java.util.Arrays.copyOfRange(b, from, b.length));
        return l;
    }

    static byte[] part(byte[] b, int kind) {
        for (int i = 0; i + 4 < b.length; i++) {
            if (b[i] == 0 && b[i + 1] == 0 && b[i + 2] == 1 && (b[i + 3] & 31) == kind) {
                int e = i + 3;
                while (e + 2 < b.length && !(b[e] == 0 && b[e + 1] == 0 && b[e + 2] <= 1)) e++;
                return java.util.Arrays.copyOfRange(b, i, e);
            }
        }
        throw new IllegalStateException("no part " + kind);
    }

    static boolean key(byte[] b) {
        for (int i = 0; i + 3 < b.length; i++) if (b[i] == 0 && b[i + 1] == 0 && b[i + 2] == 1 && (b[i + 3] & 31) == 5) return true;
        return false;
    }

    public static void main(String[] a) throws Exception {
        byte[] v = Files.readAllBytes(Paths.get(a[2])), s = Files.readAllBytes(Paths.get(a[3]));
        int fps = Integer.parseInt(a[4]);
        List<byte[]> pictures = pictures(v), sounds = new ArrayList<>();
        for (int i = 0; i + 7 < s.length; ) {
            int n = (s[i + 3] & 3) << 11 | (s[i + 4] & 255) << 3 | (s[i + 5] & 255) >> 5;
            sounds.add(java.util.Arrays.copyOfRange(s, i + 7, i + n));
            i += n;
        }
        Live live;
        try {
            live = new Live(a[0], a[1], () -> System.out.println("wants a whole picture"));
        } catch (java.io.IOException e) {
            System.out.println("address: " + e.getMessage());
            return;
        }
        live.start(part(v, 7), part(v, 8), new byte[] {0x11, (byte) 0x90}, 640, 360, fps);
        long begin = System.nanoTime(), end = Long.parseLong(a[5]) * 1000000;
        int state = -1;
        for (int p = 0, n = 0; ; ) {
            long now = (System.nanoTime() - begin) / 1000;
            if (now > end || live.state == Live.FAILED) break;
            for (; p * 1000000L / fps <= now; p++) {
                byte[] b = pictures.get(p % pictures.size());
                live.picture(ByteBuffer.wrap(b), p * 1000000L / fps, key(b));
            }
            for (; n * 1024 * 1000000L / 48000 <= now; n++) live.sound(ByteBuffer.wrap(sounds.get(n % sounds.size())), n * 1024 * 1000000L / 48000);
            if (live.state != state) System.out.printf("%.1f state %d %s%n", now / 1e6, state = live.state, live.reason);
            Thread.sleep(5);
        }
        long stop = System.nanoTime();
        live.finish();
        System.out.printf("end state %d %s sent %d dropped %d, finished in %d ms%n", live.state, live.reason, live.sent, live.dropped, (System.nanoTime() - stop) / 1000000);
    }
}
