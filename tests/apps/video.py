"""Look into a recorded video with ffmpeg."""
import re
import subprocess

import imageio_ffmpeg

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
fails = 0


def check(label, ok, detail=""):
    global fails
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {label}{': ' + str(detail).strip()[:300] if detail != '' else ''}", flush=True)
    return ok


def info(file):
    """Length in seconds, width, height, video and audio format; reads the whole file, so a broken one shows."""
    r = subprocess.run([FFMPEG, "-hide_banner", "-i", str(file), "-f", "null", "-"], capture_output=True, text=True, errors="replace")
    t = r.stderr
    d = re.search(r"Duration: (\d+):(\d+):([\d.]+)", t)
    v = re.search(r"Video: (\w+).*?(\d{3,5})x(\d{3,5})", t)
    a = re.search(r"Audio: (\w+)", t)
    n = re.findall(r"frame=\s*(\d+)", t)
    return {"seconds": int(d[1]) * 3600 + int(d[2]) * 60 + float(d[3]) if d else 0, "video": v and v[1], "width": int(v[2]) if v else 0,
            "height": int(v[3]) if v else 0, "audio": a and a[1], "frames": int(n[-1]) if n else 0, "errors": r.returncode or "Error" in t}


def frame(file, at):
    """One picture of the video as (width, height, RGB bytes)."""
    i = info(file)
    raw = subprocess.run([FFMPEG, "-v", "error", "-ss", str(at), "-i", str(file), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    return i["width"], i["height"], raw


def share(picture, color, box=(0, 0, 1, 1), near=40):
    """How much of a part of the picture has nearly this colour (0 to 1)."""
    w, h, raw = picture
    hit = total = 0
    for y in range(int(h * box[1]), int(h * box[3]), 4):
        for x in range(int(w * box[0]), int(w * box[2]), 4):
            p = raw[(y * w + x) * 3:(y * w + x) * 3 + 3]
            total += 1
            hit += len(p) == 3 and all(abs(a - b) <= near for a, b in zip(p, color))
    return hit / max(1, total)


def loudness(file):
    t = subprocess.run([FFMPEG, "-hide_banner", "-i", str(file), "-af", "volumedetect", "-vn", "-f", "null", "-"], capture_output=True, text=True, errors="replace").stderr
    m = re.search(r"max_volume: (-?[\d.]+) dB", t)
    return float(m[1]) if m else -99.0


def show(label, file):
    """Print a small picture into the log, so that it can be looked at later."""
    import base64
    import tempfile
    from pathlib import Path
    out = Path(tempfile.mkdtemp()) / "p.jpg"
    subprocess.run([FFMPEG, "-v", "error", "-i", str(file), "-frames:v", "1", "-vf", "scale='min(900,iw)':-2", "-q:v", "6", str(out)])
    data = base64.b64encode(out.read_bytes()).decode() if out.exists() else ""
    for i in range(0, len(data), 4000):
        print(f"PICTURE {label} {data[i:i + 4000]}", flush=True)
