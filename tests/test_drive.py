"""The owner's own Google key and clips sent with an earlier key: python3 -m unittest discover tests
No Google here: two folders stand in for what each key sees, and a small local server for Google's token page."""
import base64
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock
from urllib.parse import parse_qs

from test_alerts import ROOT, server       # sets up the temporary settings first
import cctvdrive

OWN, OWN2, OTHER = (f"{n}.apps.googleusercontent.com" for n in ("111-aaa", "111-bbb", "222-ccc"))
SECRET = "sample-secret-0001"
TODAY = time.strftime("%Y-%m-%d")


class Keys(unittest.TestCase):
    def test_the_login_before_is_kept_when_the_key_changes(self):
        c = cctvdrive.connected({}, "t1")
        self.assertEqual((list(c), "client_id" in c["gdrive"]), (["gdrive"], False))
        c = cctvdrive.connected(c, "t2")                              # same key again: nothing to keep
        self.assertNotIn("gdrive_old", c)
        c = cctvdrive.connected(c, "t3", OWN, SECRET)
        self.assertEqual((c["gdrive"]["token"], c["gdrive_old"]["token"]), ("t3", "t2"))
        c = cctvdrive.connected(c, "t4", OWN2, SECRET)                # another key of the same project sees the files
        self.assertEqual((c["gdrive"]["token"], c["gdrive_old"]["token"]), ("t4", "t2"))
        c = cctvdrive.connected(c, "t5")                              # back to the shared key
        self.assertEqual((c["gdrive"]["token"], c["gdrive_old"]["token"]), ("t5", "t4"))

    def test_only_the_owner_can_read_the_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "rclone.conf")
            conf = cctvdrive.connected({}, '{"access_token":"a%b"}', OWN, SECRET)
            cctvdrive.write(p, conf)
            self.assertEqual((os.stat(p).st_mode & 0o777, cctvdrive.read(p)), (0o600, conf))

    def test_wrong_keys_are_refused(self):
        self.assertEqual(server.drive_key("", " "), ("", ""))
        self.assertEqual(server.drive_key(f" {OWN} ", SECRET + "\n"), (OWN, SECRET))
        for cid, sec in ((OWN, ""), ("me@example.com", SECRET), ("", SECRET), (OWN, "two words here")):
            with self.assertRaises(ValueError):
                server.drive_key(cid, sec)

    def test_every_new_text_is_in_bangla_too(self):
        page, bn = (pathlib.Path(ROOT, "web", *p).read_text(encoding="utf-8") for p in (["index.html"], ["lang", "bn.js"]))
        for k in ("drvKey", "drvKeySub", "drvKeyThen", "drvOwn", "drvOld"):
            self.assertIn(f"  {k}: ", page)
            self.assertIn(f"  {k}: ", bn)


@unittest.skipUnless(shutil.which("rclone"), "needs rclone")
class WithRclone(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.conf = os.path.join(self.d, "rclone.conf")
        for n in ("new", "old", "run"):
            os.makedirs(os.path.join(self.d, n))
        cctvdrive.write(self.conf, {n: {"type": "alias", "remote": os.path.join(self.d, f), "token": "sample"}
                                    for n, f in (("gdrive", "new"), ("gdrive_old", "old"))})
        for p in (mock.patch.object(server, "RCLONE_CONF", self.conf), mock.patch.dict(server._drive_ls, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def clip(self, where, name, day=TODAY, age=0, size=1000):
        p = os.path.join(self.d, where, "CCTV", "Gate", day, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.truncate(size)
        os.utime(p, (time.time() - age * 86400,) * 2)
        return p

    def clean(self, **limits):
        env = dict(os.environ, RCLONE_CONF=self.conf, CCTV_RUN=os.path.join(self.d, "run"), CCTV_LIB=os.path.join(ROOT, "lib"))
        if limits:
            env["CCTV_CONF"] = os.path.join(self.d, "cctv.conf")
            with open(env["CCTV_CONF"], "w") as f:
                f.write("[general]\n" + "".join(f"{k} = {v}\n" for k, v in limits.items()))
        r = subprocess.run([sys.executable, os.path.join(ROOT, "bin", "cctv-drive-clean")], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.d, "run", "drive-usage.json")) as f:
            return json.load(f)

    def test_clips_of_both_keys_are_listed_once(self):
        self.clip("new", "[20s] 10-00-00.mp4")
        self.clip("old", "[20s] 10-00-00.mp4")
        self.clip("old", "[20s] 09-00-00.mp4")
        path = f"gdrive:CCTV/Gate/{TODAY}"
        self.assertEqual(sorted((x["Name"], x["Remote"].split(":")[0]) for x in server.drive_ls_all(path)),
                         [("[20s] 09-00-00.mp4", "gdrive_old"), ("[20s] 10-00-00.mp4", "gdrive")])

    def test_a_dead_old_key_does_not_hide_the_new_clips(self):
        self.clip("new", "[20s] 10-00-00.mp4")
        c = cctvdrive.read(self.conf)
        c["gdrive_old"]["type"] = "no-such-type"
        cctvdrive.write(self.conf, c)
        self.assertEqual(len(server.drive_ls_all(f"gdrive:CCTV/Gate/{TODAY}")), 1)
        self.assertEqual(self.clean()["clips"], 1)
        self.assertIn("gdrive_old", cctvdrive.read(self.conf))        # it may answer again later

    def test_old_clips_go_by_age_and_then_the_old_login(self):
        new, late = self.clip("new", "a.mp4"), self.clip("old", "b.mp4", age=9)
        fresh = self.clip("old", "c.mp4", age=1)
        self.assertEqual(self.clean()["clips"], 2)
        self.assertEqual([os.path.exists(p) for p in (new, late, fresh)], [True, False, True])
        self.assertIn("gdrive_old", cctvdrive.read(self.conf))
        os.utime(fresh, (time.time() - 9 * 86400,) * 2)
        self.assertEqual(self.clean()["clips"], 1)
        self.assertEqual(list(cctvdrive.read(self.conf)), ["gdrive"])
        self.assertTrue(os.path.exists(new))

    def test_the_size_limit_counts_both_and_takes_the_oldest(self):
        mb = 1024 ** 2
        old = self.clip("old", "a.mp4", age=2, size=300 * mb)
        new = [self.clip("new", f"{i}.mp4", age=1 - i / 10, size=300 * mb) for i in range(2)]
        self.assertEqual(self.clean(drive_max_gb=0.7)["clips"], 3)    # counted before the oldest goes
        self.assertEqual([os.path.exists(p) for p in (old, *new)], [False, True, True])

    def upload(self, clips):
        """A run of the real cctv-upload for minutes of today, each with motion all through."""
        for n in ("rec", "state"):
            os.makedirs(os.path.join(self.d, n), exist_ok=True)
        cams = os.path.join(self.d, "cameras.conf")
        with open(cams, "w") as f:
            f.write("[cam1]\nname = Gate\ntype = custom\nhost = 192.168.0.10\nmain_path = /m\nsub_path = /s\nmode = continuous\nenabled = yes\n")
        day = os.path.join(self.d, "rec", "Gate", TODAY)
        os.makedirs(day, exist_ok=True)
        with open(os.path.join(day, "events.jsonl"), "a") as f:
            for n in clips:
                t = time.mktime(time.strptime(f"{TODAY} {n}", "%Y-%m-%d %H-%M-%S"))
                with open(os.path.join(day, n + ".mp4"), "wb") as v:
                    v.write(b"sample")
                os.utime(os.path.join(day, n + ".mp4"), (time.time() - 60,) * 2)
                f.write(json.dumps({"e": "start", "t": t}) + "\n" + json.dumps({"e": "end", "t": t + 59}) + "\n")
        env = dict(os.environ, RCLONE_CONF=self.conf, CCTV_RUN=os.path.join(self.d, "run"), CCTV_CAMS=cams,
                   CCTV_REC=os.path.join(self.d, "rec"), CCTV_UPLOADED=os.path.join(self.d, "state", "uploaded.txt"))
        r = subprocess.run([sys.executable, os.path.join(ROOT, "bin", "cctv-upload")], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(self.d, "run", "upload.json")) as f:
            self.assertEqual(json.load(f)["state"], "ok", r.stdout + r.stderr)

    def on_drive(self, where):
        return sorted(f[-12:] for _, _, fs in os.walk(os.path.join(self.d, where)) for f in fs)

    def test_everything_on_drive_deleted_by_hand(self):
        self.upload(["00-00-00"])
        self.clip("old", "b.mp4", age=1)
        self.assertEqual((self.on_drive("new"), self.clean()["clips"]), (["00-00-00.mp4"], 2))
        for n in ("new", "old"):
            shutil.rmtree(os.path.join(self.d, n, "CCTV"))
        usage = self.clean()                                          # before the next motion: nothing there, no error
        self.assertEqual((usage["clips"], usage["bytes"]), (0, 0))
        self.assertEqual(list(cctvdrive.read(self.conf)), ["gdrive"])  # the earlier login has nothing left to show
        self.upload(["00-01-00"])                                     # the folder is made again, only new clips go
        self.assertEqual((self.on_drive("new"), self.clean()["clips"]), (["00-01-00.mp4"], 1))

    def test_connecting_with_an_own_key(self):
        """The real rclone asks for the token with the owner's key, and the shared login stays as the old one."""
        asked = []

        class Google(BaseHTTPRequestHandler):
            def do_POST(self):
                q = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
                asked.append((q.get("client_id", [""])[0], q.get("client_secret", [""])[0], self.headers.get("Authorization")))
                body = json.dumps({"access_token": "new", "refresh_token": "r", "token_type": "Bearer", "expires_in": 3600}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        srv = HTTPServer(("127.0.0.1", 0), Google)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        cctvdrive.write(self.conf, cctvdrive.connected({}, '{"access_token":"shared"}'))
        with mock.patch.dict(os.environ, RCLONE_DRIVE_TOKEN_URL=f"http://127.0.0.1:{srv.server_port}/token"), \
                mock.patch.object(server, "drive_status", lambda check=False: {}):
            url = server.drive_start(OWN, SECRET)
            self.assertIn("client_id=" + OWN, url)
            self.assertNotIn(SECRET, url)
            args = pathlib.Path(f"/proc/{server._drive['proc'].pid}/cmdline")
            self.assertNotIn(SECRET, args.read_text() if args.exists() else "")
            server.drive_finish(f"http://127.0.0.1:53682/?state={server._drive['state']}&code=sample")
        c = cctvdrive.read(self.conf)
        basic = "Basic " + base64.b64encode(f"{OWN}:{SECRET}".encode()).decode()
        self.assertTrue(asked[-1][:2] == (OWN, SECRET) or asked[-1][2] == basic, asked)
        self.assertEqual((c["gdrive"]["client_id"], c["gdrive"]["client_secret"], json.loads(c["gdrive"]["token"])["access_token"]),
                         (OWN, SECRET, "new"))
        self.assertEqual(json.loads(c["gdrive_old"]["token"])["access_token"], "shared")
        with mock.patch.object(server, "drive_ready", lambda: True):
            self.assertNotIn(SECRET, json.dumps(server.drive_status()))


if __name__ == "__main__":
    unittest.main()
