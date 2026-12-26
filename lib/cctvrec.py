"""Recording layout helpers shared by the recorder, uploader, cleaner and web server.

<rec>/<cam>/<YYYY-MM-DD>/
    HH-MM-SS.mp4      continuous 1-minute segment (start time, local); on the SSD, finished
                      minutes are later joined into longer files (bin/cctv-merge), whose real
                      length is kept in .merged.json (same folder)
    HH-MM-SS.jpg      thumbnail of that segment
    m-HH-MM-SS.jpg    snapshot taken when motion started (from Motion)
    events.jsonl      {"e": "start"|"end"|"pic", "t": epoch, ["f": file]}
    low/HH-MM-SS.mp4  "smart" mode: 24/7 low-resolution copy (sub stream); the full-quality
                      segments above are then kept only around motion
"""
import json
import os
import re
import subprocess
import time
from datetime import datetime, timedelta

SEG_RE = re.compile(r"^(\d{2})-(\d{2})-(\d{2})\.mp4$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SEGMENT_SECONDS = int(os.environ.get("CCTV_SEGMENT_SECONDS", 60))
LOW = "low"
MIN_EVENT_SECONDS = 1.0
MERGE_INDEX = ".merged.json"     # {"HH-MM-SS.mp4": seconds} for joined (longer) files


def merged_index(folder):
    try:
        with open(os.path.join(folder, MERGE_INDEX), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_merged_index(folder, idx):
    tmp = os.path.join(folder, MERGE_INDEX + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(idx, f)
    os.replace(tmp, os.path.join(folder, MERGE_INDEX))


def seg_epoch(date, name):
    m = SEG_RE.match(name)
    if not m:
        return None
    return time.mktime(time.strptime(f"{date} {m.group(1)}:{m.group(2)}:{m.group(3)}", "%Y-%m-%d %H:%M:%S"))


def midnight(date):
    return time.mktime(time.strptime(date, "%Y-%m-%d"))


def read_events(daydir, now=None):
    """Return [(start, end, pic)] epochs; an open event ends at `now`."""
    now = now or time.time()
    out, cur = [], None
    try:
        with open(os.path.join(daydir, "events.jsonl"), encoding="utf-8") as f:
            for line in f:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get("e") == "start":
                    if cur:                      # previous event never got an "end" (restart/crash)
                        cur[1] = max(cur[0], e["t"])
                        out.append(cur)
                    cur = [e["t"], None, None]
                elif e.get("e") == "end" and cur:
                    cur[1] = max(cur[0], e["t"])
                    out.append(cur)
                    cur = None
                elif e.get("e") == "pic":
                    tgt = cur or (out[-1] if out else None)
                    if tgt and not tgt[2]:
                        tgt[2] = e.get("f")
    except OSError:
        pass
    if cur:
        # open event: still going, unless it is from long ago (crash) -> cap at 10 min
        cur[1] = None if now - cur[0] < 600 else cur[0] + 600
        out.append(cur)
    # a blip of under a second is noise (an insect, a flicker), not an event
    return [tuple(x) for x in out if x[1] is None or x[1] - x[0] >= MIN_EVENT_SECONDS]


def motion_active(rec, cam, now=None):
    now = now or time.time()
    d = os.path.join(cam_dir(rec, cam), datetime.fromtimestamp(now).strftime("%Y-%m-%d"))
    ev = read_events(d, now)
    return bool(ev) and ev[-1][1] is None


def segments(daydir, date, now=None, low=False):
    """List segments with start/end epochs. A segment's end is the next one's start
    (capped at SEGMENT_SECONDS+5), or its mtime for the newest one.
    low=True lists the low-resolution copies in <day>/low/."""
    now = now or time.time()
    if low:
        daydir = os.path.join(daydir, LOW)
    try:
        names = sorted(n for n in os.listdir(daydir) if SEG_RE.match(n))
    except OSError:
        return []
    idx = merged_index(daydir)
    segs = []
    for n in names:
        p = os.path.join(daydir, n)
        try:
            st = os.stat(p)
        except OSError:
            continue
        segs.append({"name": n, "path": p, "start": seg_epoch(date, n), "size": st.st_size, "mtime": st.st_mtime,
                     "low": low, "rel": f"{LOW}/{n}" if low else n, "merged": n in idx})
    for i, s in enumerate(segs):
        nxt = segs[i + 1]["start"] if i + 1 < len(segs) else None
        if s["merged"]:                          # joined file: its length is known
            end = s["start"] + float(idx[s["name"]])
        elif nxt:
            end = min(nxt, s["start"] + SEGMENT_SECONDS + 5)
        else:
            end = max(s["start"] + 1, min(s["mtime"], now))
        s["end"] = end
        s["done"] = s["merged"] or nxt is not None or now - s["mtime"] > 30
    return segs


def merged_segments(daydir, date, now=None, prefer_low=False):
    """What to play: full-quality segments, and the low copy wherever no full one exists.
    A low file that is only partly covered (joined files are long) is cut into pieces:
    "fstart" is the start time of the file itself, "start"/"end" the part to play."""
    main = segments(daydir, date, now, low=prefer_low)     # prefer_low: SD playback (light on the network)
    for s in main:
        s["fstart"] = s["start"]
    cover = sorted((s["start"], s["end"]) for s in main)
    out = list(main)
    for s in segments(daydir, date, now, low=not prefer_low):
        a = s["start"]
        for c0, c1 in cover:
            if c1 <= a or c0 >= s["end"]:
                continue
            if c0 - a >= 2:
                out.append(dict(s, start=a, end=c0, fstart=s["start"]))
            a = max(a, c1)
        if s["end"] - a >= 2:
            out.append(dict(s, start=a, end=s["end"], fstart=s["start"]))
    return sorted(out, key=lambda s: s["start"])


def overlaps(a0, a1, intervals):
    return any(a0 < (e if e is not None else time.time()) and a1 > s for s, e in intervals)


def motion_intervals(rec, cam, days=2, pre=5, post=5, now=None):
    """Motion intervals (padded) for the last `days` days, as [(start, end_or_None)]."""
    now = now or time.time()
    out = []
    for i in range(days, -1, -1):
        date = (datetime.fromtimestamp(now) - timedelta(days=i)).strftime("%Y-%m-%d")
        for s, e, _ in read_events(os.path.join(cam_dir(rec, cam), date), now):
            out.append((s - pre, (e + post) if e is not None else None))
    return out


# ---- camera folders: on disk (and on Drive) each camera's folder carries its NAME, e.g.
# "Imou Ranger 2 Pro/2026-11-16/..."; code keeps using the id (cam1). Old "cam1" folders still work.
_names = {"mtime": None, "map": {}}


def safe_folder(name):
    n = re.sub(r"[^\w \-().,&+]+", " ", name or "", flags=re.UNICODE)
    return re.sub(r"\s+", " ", n).strip(" .") or None


def folder_names():
    """{cam_id: folder name} from cameras.conf (cached until the file changes)."""
    try:
        import cctvconf
        path = cctvconf.CAMS_PATH
        mt = os.path.getmtime(path)
        if mt != _names["mtime"]:
            out = {}
            for c in cctvconf.load_cameras():
                n = safe_folder(c.get("name")) or c["id"]
                out[c["id"]] = n if n not in out.values() else f"{n} ({c['id']})"
            _names.update(mtime=mt, map=out)
    except Exception:  # noqa: BLE001  (no config / unreadable: fall back to ids)
        pass
    return _names["map"]


def cam_dir(rec, cam):
    """Folder of camera `cam` on storage `rec` (falls back to a legacy cam1-style folder)."""
    name = folder_names().get(cam, cam)
    p = os.path.join(rec, name)
    if name != cam and not os.path.isdir(p) and os.path.isdir(os.path.join(rec, cam)):
        return os.path.join(rec, cam)
    return p


def cams_in(rec):
    """Camera ids that have a folder on this storage."""
    try:
        present = set(d for d in os.listdir(rec) if os.path.isdir(os.path.join(rec, d)))
    except OSError:
        return []
    ids = {cid for cid, n in folder_names().items() if n in present or cid in present}
    ids |= {d for d in present if re.match(r"^cam\d+$", d)}      # removed cameras' old folders
    return sorted(ids)


def dates_of(rec, cam):
    try:
        return sorted((d for d in os.listdir(cam_dir(rec, cam)) if DATE_RE.match(d)), reverse=True)
    except OSError:
        return []


def all_segments(rec, now=None):
    """Every segment on this storage: dicts with cam/date/start/end/path/size."""
    out = []
    for cam in cams_in(rec):
        for date in dates_of(rec, cam):
            for low in (False, True):
                for s in segments(os.path.join(cam_dir(rec, cam), date), date, now, low):
                    s["cam"], s["date"] = cam, date
                    out.append(s)
    return out


def has_sound(path):
    """True/False: an MP4 file has a sound track or not (read from its header, without ffprobe).
    None when that can't be told (unreadable, or nothing written yet)."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            pos = 0
            while pos + 8 <= size:
                f.seek(pos)
                head = f.read(16)
                n, kind = int.from_bytes(head[:4], "big"), head[4:8]
                if n == 1:                       # 64-bit size
                    n = int.from_bytes(head[8:16], "big")
                elif n == 0:                     # up to the end of the file
                    n = size - pos
                if n < 8:
                    return None
                if kind == b"moov":
                    f.seek(pos)
                    return b"soun" in f.read(min(n, 32 << 20))
                pos += n
    except OSError:
        pass
    return None


# ---------- broken timestamps ----------
# Some cameras (seen on the Meari S1 Plus sub stream) send frame times 1 tick apart instead of
# 1/fps apart: a 60-second file then says it is 0.01 s long, and players show one frame and "end".
# The pictures are all there, so the times can be rebuilt (copy, no re-encoding).

def probe_video_ts(path):
    """(video packets, video duration in s, time base) or None."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets",
                            "-show_entries", "stream=nb_read_packets,time_base,codec_name:format=duration",
                            "-of", "json", path], capture_output=True, text=True, timeout=60)
        j = json.loads(r.stdout or "{}")
        st = (j.get("streams") or [{}])[0]
        n = int(st.get("nb_read_packets") or 0)
        num, den = (st.get("time_base") or "1/90000").split("/")
        dur = float((j.get("format") or {}).get("duration") or 0)
        return n, dur, int(num) / int(den), st.get("codec_name")
    except (OSError, ValueError, subprocess.TimeoutExpired, ZeroDivisionError):
        return None


def ts_broken(info):
    """True when the file has far more frames than its length allows (over 200 fps)."""
    if not info:
        return False
    n, dur = info[0], info[1]
    return n >= 20 and (dur <= 0 or n / dur > 200)


def real_span(path):
    """How long a 1-minute file really covers: up to the next file's start (else the usual length)."""
    d, name = os.path.split(path)
    m = SEG_RE.match(name)
    if not m:
        return SEGMENT_SECONDS
    t0 = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
    try:
        later = sorted(n for n in os.listdir(d) if SEG_RE.match(n) and n > name)
    except OSError:
        later = []
    if later:
        m2 = SEG_RE.match(later[0])
        gap = int(m2.group(1)) * 3600 + int(m2.group(2)) * 60 + int(m2.group(3)) - t0
        if 5 <= gap <= SEGMENT_SECONDS + 5:
            return gap
    return SEGMENT_SECONDS


def fix_timestamps(src, out, info=None, span=None):
    """Write a copy of src with evenly spaced frame times over its real length. True when done."""
    info = info or probe_video_ts(src)
    if not info or info[0] < 2:
        return False
    n, _, tb, codec = info
    span = span or real_span(src)
    step = max(1, round(span / n / tb))
    cmd = ["nice", "-n", "10", "ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", src, "-map", "0", "-c", "copy",
           "-bsf:v", f"setts=pts=N*{step}:dts=N*{step}",
           *(["-tag:v", "hvc1"] if codec in ("hevc", "h265") else []), "-movflags", "+faststart", "-f", "mp4", out]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return False
    if r.returncode != 0 or not os.path.exists(out):
        return False
    chk = probe_video_ts(out)
    return bool(chk) and chk[1] > 0.5 * span
