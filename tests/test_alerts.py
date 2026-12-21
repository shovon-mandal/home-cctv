"""python3 -m unittest discover tests"""
import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer

TMP = tempfile.mkdtemp()
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
for k, v in {"CCTV_REC": "rec", "CCTV_GEN_DIR": "gen", "CCTV_RUN": "run", "CCTV_USERS": "users.json", "CCTV_SECRET": "secret",
             "CCTV_CONF": "cctv.conf", "CCTV_CAMS": "cameras.conf", "CCTV_SD_BUFFER": "sd", "CCTV_SSD_DIR": "ssd/CCTV"}.items():
    os.environ[k] = os.path.join(TMP, v)
for d in ("rec", "gen", "run"):
    os.makedirs(os.path.join(TMP, d))
for n in ("cctv.conf", "cameras.conf"):
    shutil.copy(os.path.join(ROOT, n + ".example"), os.path.join(TMP, n))
sys.path[:0] = [os.path.join(ROOT, "lib"), os.path.join(ROOT, "web")]
import cctvalerts  # noqa: E402
import cctvusers  # noqa: E402
import server  # noqa: E402

REC = os.path.join(TMP, "rec")
CAMS = [{"id": "cam1", "name": "Gate"}, {"id": "cam2", "name": "Garden"}]


def event(cam, kind, t, f=None):
    d = os.path.join(REC, cam, time.strftime("%Y-%m-%d", time.localtime(t)))
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "events.jsonl"), "a") as fh:
        fh.write(json.dumps({"e": kind, "t": round(t, 1), **({"f": f} if f else {})}) + "\n")
    return d


class Alerts(unittest.TestCase):
    def setUp(self):
        for n in os.listdir(REC):
            shutil.rmtree(os.path.join(REC, n))
        cctvalerts._cache.clear()
        cctvalerts._tests.clear()
        data = {"users": {}}
        cctvusers.set_user(data, "boss", "password1", "admin")
        cctvusers.set_user(data, "guest", "password2", "viewer", ["cam2"], recordings=False)
        cctvusers.save(data)
        with open(os.path.join(TMP, "gen", "cameras.json"), "w") as f:
            json.dump(CAMS, f)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def req(self, path, token=None, cookie=None, post=False):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=20)
        h = {"Authorization": "Bearer " + token} if token else {}
        if cookie:
            h["Cookie"] = "cctv_session=" + cookie
        if post:
            h["X-Requested-With"] = "cctv"
        c.request("POST" if post else "GET", path, b"{}" if post else None, h)
        r = c.getresponse()
        body = r.read()
        c.close()
        return r.status, json.loads(body) if "json" in r.getheader("Content-Type") else body

    def login(self, name):
        return cctvusers.make_token(name, cctvusers.load()["users"][name])

    def token(self, name):
        return self.req("/api/alerts/token", cookie=self.login(name), post=True)[1]["token"]

    def test_only_new_motion(self):
        tok, now = self.token("boss"), time.time()
        event("cam1", "start", now - 60)
        event("cam1", "end", now - 30)
        first = self.req("/api/alerts?wait=5", tok)[1]
        self.assertEqual(first["events"], [])                       # nothing from before it was turned on
        got = {}
        th = threading.Thread(target=lambda: got.update(self.req("/api/alerts?wait=10&since=" + first["next"], tok)[1]))
        t0 = time.time()
        th.start()
        time.sleep(1.2)
        event("cam2", "start", time.time())
        th.join()
        self.assertLess(time.time() - t0, 4)
        self.assertEqual([(e["cam"], e["name"]) for e in got["events"]], [("cam2", "Garden")])
        self.assertEqual(self.req("/api/alerts?wait=0&since=" + got["next"], tok)[1]["events"], [])

    def test_late_written_event_of_another_camera(self):
        now = time.time()
        cur = (now - 100, {})
        event("cam1", "start", now - 10)
        ev, nxt = cctvalerts.collect(REC, CAMS, cur)
        event("cam2", "start", now - 11)                            # older, but written later
        ev2, _ = cctvalerts.collect(REC, CAMS, cctvalerts.parse_cursor(nxt))
        self.assertEqual([[e["cam"] for e in x] for x in (ev, ev2)], [["cam1"], ["cam2"]])

    def test_over_midnight(self):
        mid = time.mktime(time.strptime(time.strftime("%Y-%m-%d"), "%Y-%m-%d"))
        event("cam1", "start", mid - 60)
        event("cam1", "end", mid - 30)
        event("cam1", "start", mid + 60)
        ev, _ = cctvalerts.collect(REC, CAMS, (mid - 120, {}), now=mid + 120)
        self.assertEqual(len({e["date"] for e in ev}), 2)

    def test_bad_cursor(self):
        for c in ("", "x", "1~", "1~cam1", "nan", "1~cam1:1:2", "9" * 40, "../1"):
            self.assertIsNone(cctvalerts.parse_cursor(c), c)
        self.assertEqual(cctvalerts.parse_cursor("99999999999", 5)[0], 6)

    def test_tokens(self):
        tok = self.token("boss")
        self.assertEqual(self.req("/api/alerts")[0], 401)
        self.assertEqual(self.req("/api/alerts", self.login("boss"))[0], 401)     # a login is not an alerts key
        self.assertEqual(self.req("/api/users", cookie=tok)[0], 401)              # and the other way round
        self.assertEqual(self.req("/api/alerts", tok[:-2] + "xx")[0], 401)
        self.assertEqual(self.req("/api/alerts/token", post=True)[0], 401)
        data = cctvusers.load()
        cctvusers.set_user(data, "boss", "password9", "admin")
        cctvusers.save(data)
        self.assertEqual(self.req("/api/alerts", tok)[0], 401)                    # password changed

    def test_viewer_sees_only_own_cameras(self):
        tok, now = self.token("guest"), time.time()
        for c in ("cam1", "cam2"):
            event(c, "start", now - 5)
        r = self.req(f"/api/alerts?since={now - 60:.1f}", tok)[1]
        self.assertEqual([e["cam"] for e in r["events"]], ["cam2"])
        self.assertFalse(r["pics"])
        self.assertEqual(self.req(f"/api/alerts/pic?cam=cam2&t={now - 5:.1f}", tok)[0], 403)

    def test_picture(self):
        tok, t = self.token("boss"), round(time.time() - 3, 1)
        d = event("cam1", "start", t)
        url = f"/api/alerts/pic?cam=cam1&t={t}"
        self.assertEqual(self.req(url, tok)[0], 404)
        with open(os.path.join(d, "m-1.jpg"), "wb") as f:
            f.write(b"JPEG")
        event("cam1", "pic", t, "m-1.jpg")
        self.assertEqual(self.req(url, tok), (200, b"JPEG"))
        for bad in ("cam=cam9&t=1", "cam=cam1&t=x", "cam=cam1&t=nan", "cam=cam1&t=1e300"):
            self.assertIn(self.req("/api/alerts/pic?" + bad, tok)[0], (400, 403, 404), bad)

    def test_send_test(self):
        tok, other = self.token("boss"), self.token("guest")
        start = self.req("/api/alerts", tok)[1]["next"]
        time.sleep(0.3)
        self.assertEqual(self.req("/api/alerts/test", cookie=self.login("boss"), post=True)[0], 200)
        r = self.req("/api/alerts?since=" + start, tok)[1]
        self.assertTrue(r["events"][0]["test"])
        self.assertEqual(self.req("/api/alerts?since=" + r["next"], tok)[1]["events"], [])
        self.assertEqual(self.req("/api/alerts?since=" + start, other)[1]["events"], [])


if __name__ == "__main__":
    unittest.main()
