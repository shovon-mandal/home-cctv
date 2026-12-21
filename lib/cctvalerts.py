"""Phone alerts: the Android app keeps one request open (GET /api/alerts) and the answer comes
the moment a camera starts seeing motion. Nothing goes through another company's server or app.

The place where a phone stopped reading is a small text ("cursor") that the phone sends back:
    <time it started>~cam1:<start of the last event sent>~cam2:<...>
One time per camera, because two cameras' events can reach the disk in a different order than
they happened. A phone that was offline gets what it missed (at most BACK seconds).
"""
import os
import re
import threading
import time
from datetime import datetime, timedelta

import cctvrec

BACK = 12 * 3600                  # a phone that was off gets the last 12 hours
MAX_EVENTS = 200                  # in one answer (the rest follows in the next one)
TEST = "test"                     # pseudo camera for "Send a test"
_CUR = re.compile(r"^(\d{1,12}(?:\.\d{1,3})?)((?:~[a-z0-9]{1,12}:\d{1,12}(?:\.\d{1,3})?)*)$")

_cache, _lock = {}, threading.Lock()
_tests = {}                       # user name -> time of the last "Send a test"


def parse_cursor(text, now=None):
    """(base, {cam: last}) or None when there is no usable cursor (first request of a phone)."""
    now = now or time.time()
    m = _CUR.match(text or "")
    if not m:
        return None
    seen, top = {}, now + 1             # never from the future; 1 s, because saved times are rounded
    for part in m.group(2).split("~")[1:]:
        cam, t = part.split(":")
        seen[cam] = min(float(t), top)
    return min(float(m.group(1)), top), seen


def make_cursor(base, seen):
    return f"{base:.1f}" + "".join(f"~{c}:{t:.1f}" for c, t in sorted(seen.items()))


def _starts(daydir, now):
    """Start times of a day's motion events; the file is read again only when it changed."""
    fp = os.path.join(daydir, "events.jsonl")
    try:
        st = os.stat(fp)
    except OSError:
        return ()
    sig = (st.st_mtime_ns, st.st_size)
    with _lock:
        hit = _cache.get(fp)
        if hit and hit[0] == sig:
            return hit[1]
    out = tuple((s, pic) for s, _, pic in cctvrec.read_events(daydir, now))
    with _lock:
        if len(_cache) > 64:
            _cache.clear()
        _cache[fp] = (sig, out)
    return out


def _days(since, now):
    d, last = datetime.fromtimestamp(since).date(), datetime.fromtimestamp(now).date()
    while d <= last:
        yield d.strftime("%Y-%m-%d")
        d += timedelta(days=1)


def collect(rec, cams, cursor, user="", now=None):
    """New events after the cursor: ([{cam, name, t, date}], new cursor).
    cams: [{"id", "name"}] the user may see. cursor: from parse_cursor()."""
    now = now or time.time()
    base, seen = cursor
    seen = dict(seen)
    out = []
    for c in cams:
        last = max(seen.get(c["id"], base), now - BACK)
        for date in _days(last, now):
            for s, _ in _starts(os.path.join(cctvrec.cam_dir(rec, c["id"]), date), now):
                if round(s, 1) > round(last, 1):
                    out.append({"cam": c["id"], "name": c["name"], "t": round(s, 1), "date": date})
    out.sort(key=lambda e: e["t"])
    out = out[:MAX_EVENTS]
    for e in out:
        seen[e["cam"]] = max(seen.get(e["cam"], 0), e["t"])
    t = _tests.get(user)
    if t and t > max(seen.get(TEST, base), now - 300):
        out.append({"cam": TEST, "name": "", "t": t, "date": "", "test": True})
        seen[TEST] = t
    return out, make_cursor(base, seen)


def wait(rec, cams, text, user="", seconds=0, poll=1.0):
    """Block until there is something new (or `seconds` passed).
    rec and cams are functions: the recording folder can change (SSD plugged in) while waiting."""
    now = time.time()
    cursor = parse_cursor(text, now)
    if cursor is None:                    # a new phone: only what happens from now on
        return [], make_cursor(now - 0.1, {})     # times are kept to 0.1 s: don't lose one from this very moment
    end = time.monotonic() + seconds
    while True:
        events, nxt = collect(rec(), cams(), cursor, user)
        if events or time.monotonic() >= end:
            return events, nxt
        time.sleep(poll)


def send_test(user):
    _tests[user] = round(time.time(), 1)


def picture(folders, t):
    """The snapshot Motion took for the event that started at t, or None (not written yet).
    folders: the camera's day folder on every disk it can be on."""
    for d in folders:
        for s, pic in _starts(d, time.time()):
            if pic and abs(s - t) < 0.2 and re.match(r"^[A-Za-z0-9_.\-]+$", pic):
                for d2 in folders:
                    fp = os.path.join(d2, pic)
                    if os.path.isfile(fp) and os.path.getsize(fp) > 0:
                        return fp
    return None
