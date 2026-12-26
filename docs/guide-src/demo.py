"""The dashboard with made-up cameras, recordings and accounts, for the pictures in the user guide.
   python3 demo.py <empty folder> <port>        (started by shots.mjs; needs pictures/ made by it in that folder)
Nothing here talks to a camera, to Google or to the real settings of this computer."""
import json
import os
import random
import shutil
import sys
import time

TMP, PORT = os.path.abspath(sys.argv[1]), sys.argv[2]
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
P = lambda *a: os.path.join(TMP, *a)
for k, v in {"CCTV_REC": "ssd/CCTV", "CCTV_SD_BUFFER": "sd", "CCTV_SD_BUF": "sd", "CCTV_SSD_DIR": "ssd/CCTV", "CCTV_GEN_DIR": "gen", "CCTV_RUN": "run",
             "CCTV_USERS": "users.json", "CCTV_SECRET": "secret", "CCTV_CONF": "cctv.conf", "CCTV_CAMS": "cameras.conf",
             "CCTV_BOOKMARKS": "bookmarks.json", "RCLONE_CONF": "rclone.conf", "CCTV_FOLDERS": "folders.json"}.items():
    os.environ[k] = P(v)
os.environ["CCTV_WEB_PORT"] = PORT
for d in ("ssd/CCTV", "sd", "gen", "run"):
    os.makedirs(P(d), exist_ok=True)
sys.path[:0] = [os.path.join(ROOT, "lib"), os.path.join(ROOT, "web")]

CAMS = [("cam1", "Front gate", "gate", "hikvision", "yes"), ("cam2", "Garage", "garage", "imou", "no"),
        ("cam3", "Garden", "garden", "tapo", "yes"), ("cam4", "Rooftop", "roof", "ezviz", "no")]
NOW = time.time()
TODAY = time.strftime("%Y-%m-%d")
MID = time.mktime(time.strptime(TODAY, "%Y-%m-%d"))
rnd = random.Random(7)

shutil.copy(os.path.join(ROOT, "cctv.conf.example"), P("cctv.conf"))
with open(P("cameras.conf"), "w") as f:
    for i, (cid, name, _, typ, ptz) in enumerate(CAMS):
        f.write(f"[{cid}]\nname = {name}\ntype = {typ}\nhost = 192.168.0.{21 + i}\nport = 554\nuser = admin\npassword = sample\n"
                f"main_path = /main\nsub_path = /sub\nmode = smart\nrecord_stream = main\nthreshold = 250\nptz = {ptz}\nenabled = yes\n\n")
with open(P("gen", "cameras.json"), "w") as f:
    json.dump([{"id": c, "name": n, "ptz": p == "yes", "threshold": "250"} for c, n, _, _, p in CAMS], f)
with open(P("rclone.conf"), "w") as f:
    f.write("[gdrive]\ntoken = sample\n")
with open(P("public_url"), "w") as f:
    f.write("https://cctv.example.ts.net:8443")


def day(cid, kind, date, mid, upto):
    d = P("ssd/CCTV", cid, date)
    os.makedirs(os.path.join(d, "low"))
    n = {"cam1": 14, "cam2": 6, "cam3": 9, "cam4": 3}[cid]
    evs = sorted(rnd.choice([7, 8, 9, 13, 14, 16, 17, 17, 18]) * 3600 + rnd.randrange(3500) for _ in range(n))
    evs = [e for e in evs if mid + e < upto - 900]
    if upto == NOW:
        evs.append(int(NOW - mid - {"cam1": 260, "cam2": 1500, "cam3": 700, "cam4": 4000}[cid]))
    pic = lambda sec: P("pictures", f"{kind}-{'night' if sec < 6 * 3600 or sec > 18 * 3600 else 'day'}.jpg")
    hms = lambda sec: time.strftime("%H-%M-%S", time.gmtime(sec))
    hq = {m for e in evs for m in range((e - 5) // 60, (e + 50) // 60 + 1)}
    with open(os.path.join(d, "events.jsonl"), "w") as f:
        last = -99
        for e in evs:
            if e < last + 60:
                continue
            last, shot = e, f"m-{hms(e)}.jpg"
            os.link(pic(e), os.path.join(d, shot))
            for x in ({"e": "start", "t": mid + e}, {"e": "pic", "t": mid + e, "f": shot}, {"e": "end", "t": mid + e + rnd.randrange(12, 48)}):
                f.write(json.dumps(x) + "\n")
    m, end = 0, int((upto - mid) // 60)
    while m < end:
        if not (cid == "cam2" and 11 * 60 <= m < 11 * 60 + 40):       # a gap, to show what one looks like
            name = hms(m * 60)
            os.link(P("pictures", "clip.webm"), os.path.join(d, "low", name + ".mp4"))
            if m in hq or m == end - 1:
                os.link(P("pictures", "clip.webm"), os.path.join(d, name + ".mp4"))
            os.link(pic(m * 60), os.path.join(d, name + ".jpg"))
        m += 1


import cctvrec  # noqa: E402
cctvrec.cam_dir = lambda root, cam: os.path.join(root, cam)
for cid, _, kind, _, _ in CAMS:
    day(cid, kind, TODAY, MID, NOW)
    y = time.strftime("%Y-%m-%d", time.localtime(MID - 40000))
    day(cid, kind, y, time.mktime(time.strptime(y, "%Y-%m-%d")), MID)
os.utime(P("pictures", "clip.webm"), (NOW + 7200, NOW + 7200))          # "still recording"

GB = 1024 ** 3
run = lambda name, obj: json.dump(obj, open(P("run", name), "w"))
run("storage.json", {"mode": "ssd", "ejected": False, "ssd_present": True, "rec_bytes": 86 * GB, "ssd_cap": 200 * GB, "total": 465 * GB,
                     "used": 142 * GB, "avail": 323 * GB, "sd_buffer_bytes": int(.4 * GB), "sd_buffer_cap": 7 * GB})
run("upload.json", {"state": "ok", "message": "Drive has every motion clip", "time": NOW - 130, "pending": 0,
                    "recent": [{"cam": n, "day": TODAY, "file": time.strftime("%H-%M-00.mp4", time.localtime(NOW - s)), "size": z, "t": NOW - s + 90}
                               for n, s, z in (("Front gate", 400, 9.4e6), ("Garden", 900, 7.1e6), ("Garage", 1700, 8.2e6))]})
run("drive-usage.json", {"clips": 214, "bytes": 2.1 * GB, "cap": 12 * GB, "keep_days": 5, "time": NOW - 600,
                         "per_cam": {"Front gate": 96, "Garage": 41, "Garden": 58, "Rooftop": 19}})
run("update.json", {"state": "ok", "message": "Up to date", "version": "abc1234 · 2026-01-01 10:00", "time": NOW - 240})
run("recorder.json", {**{k: {"recording": True, "sound": c[0] != "cam4"} for c in CAMS for k in (c[0], c[0] + ":low")}, "_time": NOW + 7200})
run("apply.json", {"ok": True, "message": "", "time": 0})
json.dump([{"id": "1", "cam": "cam1", "date": TODAY, "ts": NOW - 5400, "note": "Parcel delivered"},
           {"id": "2", "cam": "cam3", "date": TODAY, "ts": NOW - 9000, "note": "Cat in the flower bed"}], open(P("bookmarks.json"), "w"))

import cctvusers  # noqa: E402
data = {"users": {}}
cctvusers.set_user(data, "admin", "sample-password", "admin")
cctvusers.set_user(data, "rahim", "sample-password", "viewer", "*", ptz=True, extra={"download": True})
cctvusers.set_user(data, "guest", "sample-password", "viewer", ["cam1"], recordings=False)
cctvusers.save(data)

import server  # noqa: E402
server.local_sources = lambda: [("ssd", P("ssd/CCTV")), ("sd", P("sd"))]
server.cpu_temp = lambda: 52.0
server.os.getloadavg = lambda: (0.24 * (os.cpu_count() or 1), .2, .2)
server.share_info = lambda host="": {"lan_url": "http://192.168.0.10:8085", "public_url": server._public_url(), "app_url": server.APP_URL}
server.limits_info = lambda: {"sd_buffer_gb": 7, "ssd_max_gb": 200, "drive_max_gb": 12, "drive_keep_days": 5, "sd_total_gb": 29.1, "sd_free_gb": 18.4,
                              "sd_buffer_used_gb": .4, "sd_buffer_max_gb": 16.8, "sd_keep_free_gb": 2}
server.drive_status = lambda check=False: {"configured": True, "remote": "gdrive:CCTV", "max_gb": "12", "ok": True, "client_id": "", "old": False, "keep_days": "5",
                                           "about": {"total": 15 * GB, "used": 4.3 * GB, "free": 10.7 * GB}}
kinds = {c: k for c, _, k, _, _ in CAMS}
server.Handler.event_thumb = lambda self, q, user: self.serve_file(
    P("pictures", f"{kinds[q['cam'][0]]}-{'night' if time.localtime(float(q['t'][0])).tm_hour >= 18 else 'day'}.jpg"), "image/jpeg")
health = server.health_info
server.health_info = lambda: {**health(), "uptime": 9 * 86400 + 5 * 3600, "mem_total": 2 * GB, "mem_used": int(.9 * GB)}
server.probe = lambda url: {"ok": True, "codec": "h264", "width": 640 if "/sub" in url else 2560, "height": 360 if "/sub" in url else 1440}
server.onvif.get_picture = lambda *a: {"imaging": True, "wdr": "ON", "wdr_modes": ["ON", "OFF"], "brightness": 50, "brightness_range": [0, 100],
                                       "saturation": 55, "saturation_range": [0, 100],
                                       "encoder": {"width": 2560, "height": 1440, "encoding": "H264", "bitrate": 3072, "fps": 20, "editable": True,
                                                   "bitrate_max": 6144, "resolutions": [[2560, 1440], [1920, 1080]]}}
server.main()
