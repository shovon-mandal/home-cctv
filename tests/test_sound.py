"""Sound in recordings: python3 -m unittest discover tests"""
import http.client
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

from test_alerts import ROOT, TMP, cctvusers, server       # sets up the temporary settings first
import cctvconf
import cctvrec


def tool(name):
    path = os.path.join(ROOT, "bin", name)
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


recorder, apply_, merge = tool("cctv-recorder"), tool("cctv-apply"), tool("cctv-merge")
MAIN, SUB = "rtsp://127.0.0.1:8554/cam1", "rtsp://127.0.0.1:8554/cam1_sub"


def cam(**kw):
    return {"id": "cam1", "name": "Gate", "type": "custom", "host": "192.168.0.10", "main_path": "/m", "sub_path": "/s", **kw}


class Config(unittest.TestCase):
    def entry(self, **kw):
        apply_.gen_recorders([cctvconf.normalize_cam("cam1", cam(**kw))], TMP)
        with open(os.path.join(TMP, "recorder.json")) as f:
            return json.load(f)[0]

    def test_on_unless_turned_off(self):
        self.assertTrue(self.entry()["audio"])                       # cameras saved before this setting existed
        self.assertFalse(self.entry(record_audio="no")["audio"])
        self.assertFalse(self.entry(audio="no")["audio"])

    def test_low_quality_recording_can_use_the_main_sound(self):
        self.assertEqual(self.entry(mode="continuous", record_stream="sub")["snd_src"], MAIN)
        self.assertNotIn("snd_src", self.entry(mode="continuous"))


class Update(unittest.TestCase):
    def test_new_recorder_runs_after_an_update(self):
        """cctv-apply only starts the recorder; without a restart the old program goes on (no sound, no status)."""
        with open(os.path.join(ROOT, "install.sh"), encoding="utf-8") as f:
            text = f.read()
        self.assertGreater(text.find("\nsystemctl restart cctv-recorder"), text.find("\n/opt/cctv/bin/cctv-apply || true"))


class Recorder(unittest.TestCase):
    def cam(self, low=False, **cfg):
        return recorder.Cam({"id": "cam1", "src": MAIN, "low_src": SUB, "audio": True, **cfg}, low=low)

    def start(self, c, streams):
        """Start with made-up streams {url: (video, sound)}; returns ffmpeg's arguments (None: not started)."""
        with mock.patch.object(recorder, "probe", lambda u, sound_only=False: streams.get(u, (None, False))), \
                mock.patch.object(recorder.subprocess, "Popen") as p:
            c.start()
        return p.call_args[0][0] if p.called else None

    def test_sound_comes_from_the_stream_that_has_it(self):
        both = {MAIN: ("h264", True), SUB: ("h264", False)}
        self.assertIn("0:a:0?", self.start(self.cam(), both))
        self.assertIn("1:a:0?", self.start(self.cam(low=True), both))
        self.assertIn("1:a:0?", self.start(self.cam(src=SUB, snd_src=MAIN), both))
        self.assertIn("0:a:0?", self.start(self.cam(src=SUB, snd_src=MAIN), {**both, SUB: ("h264", True)}))

    def test_picture_is_recorded_without_a_microphone(self):
        mute = {MAIN: ("h264", False), SUB: ("h264", False)}
        for low in (False, True):
            self.assertIn("-an", self.start(self.cam(low=low), mute))
        self.assertIn("-an", self.start(self.cam(audio=False), {MAIN: ("h264", True)}))

    def test_sound_survives_a_camera_that_was_away(self):
        c = self.cam()
        for _ in range(10):
            self.assertIsNone(self.start(c, {}))
        self.assertIn("0:a:0?", self.start(c, {MAIN: ("h264", True)}))

    def test_unusable_sound_is_given_up_and_tried_again(self):
        c, ok = self.cam(), {MAIN: ("h264", True)}
        for _ in range(3):
            self.assertIn("0:a:0?", self.start(c, ok))
            c.proc = mock.Mock(poll=lambda: 1)
            c.poll()
        self.assertIn("-an", self.start(c, ok))
        c.proc = mock.Mock(poll=lambda: None)
        c.started, c.snd_next = time.time() - 300, time.time() - 1
        with mock.patch.object(recorder, "probe", lambda u, sound_only=False: ("h264", True)):
            c.poll()
        self.assertIn("0:a:0?", self.start(c, ok))


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is not installed")
class Files(unittest.TestCase):
    def clip(self, path, sound, frag=True):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=64x64:r=5", "-f", "lavfi", "-i", "sine=r=8000",
                        "-t", "60", "-map", "0:v", *(["-map", "1:a", "-c:a", "aac"] if sound else []), "-c:v", "mpeg4",
                        *(["-movflags", "+frag_keyframe+empty_moov"] if frag else []), path], check=True)
        return path

    def test_has_sound(self):
        for frag in (True, False):
            for sound in (True, False):
                p = self.clip(os.path.join(TMP, "x", "a.mp4"), sound, frag)
                self.assertIs(cctvrec.has_sound(p), sound)
                self.assertIs(recorder.sound_saved(p), sound)
        self.assertIsNone(cctvrec.has_sound(os.path.join(ROOT, "README.md")))

    def test_joining_keeps_the_sound(self):
        """A minute without sound in front must not take the sound from the ones after it."""
        date = "2026-01-02"
        d = os.path.join(TMP, "merge", date)
        for i, sound in enumerate([False, False, True, True]):
            p = self.clip(os.path.join(d, f"10-0{i}-00.mp4"), sound)
            end = cctvrec.seg_epoch(date, os.path.basename(p)) + 60
            os.utime(p, (end, end))
        merge.merge_folder(d, date, False, 900, 0, set(), time.time())
        self.assertEqual({n: cctvrec.has_sound(os.path.join(d, n)) for n in sorted(os.listdir(d)) if n.endswith(".mp4")},
                         {"10-00-00.mp4": False, "10-02-00.mp4": True})


class Switch(unittest.TestCase):
    def setUp(self):
        data = {"users": {}}
        cctvusers.set_user(data, "boss", "password1", "admin")
        cctvusers.set_user(data, "guest", "password2", "viewer", "*")
        cctvusers.save(data)
        self.cookies = {u: "cctv_session=" + cctvusers.make_token(u, data["users"][u]) for u in data["users"]}
        self.addCleanup(shutil.copy, os.path.join(ROOT, "cameras.conf.example"), cctvconf.CAMS_PATH)
        cctvconf.save_cameras([cam(), cam(id="cam2", name="Room")])
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def post(self, path, body, user="boss"):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=20)
        c.request("POST", path, json.dumps(body), {"Cookie": self.cookies[user], "X-Requested-With": "cctv"})
        r = c.getresponse()
        r.read()
        c.close()
        return r.status

    def state(self):
        return [c["record_audio"] for c in cctvconf.load_cameras()]

    def test_switch(self):
        url = "/api/admin/cameras/sound"
        self.assertEqual(self.state(), [True, True])
        self.assertEqual(self.post(url, {"id": "cam2", "on": False}), 200)
        self.assertEqual(self.state(), [True, False])
        self.assertEqual(self.post("/api/admin/cameras/save", cam(id="cam2", name="Bedroom")), 200)
        self.assertEqual(self.state(), [True, False])                # the camera form leaves it alone
        self.assertEqual(self.post(url, {"id": "all", "on": False}), 200)
        self.assertEqual(self.state(), [False, False])
        self.assertEqual(self.post("/api/admin/cameras/save", {**cam(name="New one"), "id": None}), 200)
        self.assertEqual(self.state(), [False, False, True])         # a new camera starts with sound on
        self.assertEqual(self.post(url, {"id": "all", "on": False}), 200)
        self.assertEqual(self.post(url, {"id": "all", "on": True}, "guest"), 403)
        self.assertEqual(self.post(url, {"id": "cam9", "on": True}), 404)
        self.assertEqual(self.state(), [False, False, False])


if __name__ == "__main__":
    unittest.main()
