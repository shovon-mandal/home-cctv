"""The user guides in docs/ and how the dashboard serves them: python3 -m unittest discover tests"""
import http.client
import os
import re
import threading
import unittest
from http.server import ThreadingHTTPServer

from test_alerts import ROOT, cctvusers, server       # sets up the temporary settings first

try:
    import pypdf
except ImportError:
    pypdf = None


class Guide(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = {"users": {}}
        cctvusers.set_user(data, "boss", "password1", "admin")
        cctvusers.set_user(data, "guest", "password2", "viewer", [])
        cctvusers.save(data)
        cls.cookie = "cctv_session=" + cctvusers.make_token("guest", data["users"]["guest"])
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.srv.daemon_threads = True
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def get(self, path, login=True):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=20)
        c.request("GET", path, headers={"Cookie": self.cookie} if login else {})
        r = c.getresponse()
        body = r.read()
        c.close()
        return r, body

    def test_every_user_can_read_and_download_both(self):
        for lang, name in server.GUIDES.items():
            r, body = self.get("/api/guide/" + lang)
            self.assertEqual((r.status, r.getheader("Content-Type"), body[:5]), (200, "application/pdf", b"%PDF-"))
            self.assertIsNone(r.getheader("Content-Disposition"))
            r, body = self.get(f"/api/guide/{lang}?download=1")
            self.assertIn(name, r.getheader("Content-Disposition"))

    def test_nothing_else_is_served(self):
        self.assertEqual(self.get("/api/guide/bn", login=False)[0].status, 401)
        for p in ("/api/guide/xx", "/api/guide/../CAMERAS.md", "/vendor/pdfjs/VERSION"):
            self.assertEqual(self.get(p)[0].status, 404, p)

    def test_viewer_files(self):
        for n in ("pdf.min.js", "pdf.worker.min.js"):
            r, body = self.get("/vendor/pdfjs/" + n)
            self.assertEqual(r.status, 200)
            self.assertIn("javascript", r.getheader("Content-Type"))

    def test_same_file_names_everywhere(self):
        for f in ("web/index.html", "docs/guide-src/build.mjs", "README.md"):
            with open(os.path.join(ROOT, f), encoding="utf-8") as fh:
                text = fh.read()
            for name in server.GUIDES.values():
                self.assertIn(name, text, f)

    @unittest.skipUnless(pypdf, "pypdf is not installed")
    def test_links(self):
        pages = {}
        for lang, name in server.GUIDES.items():
            pdf = pypdf.PdfReader(os.path.join(ROOT, "docs", name))
            pages[lang] = len(pdf.pages)
            dests = pdf.named_destinations
            to = []
            for p in pdf.pages:
                links = [a.get_object() for a in p.get("/Annots") or []]
                names = [a.get("/Dest") or (a.get("/A") or {}).get("/D") for a in links]
                to.append({pdf.get_destination_page_number(dests[str(n)]) for n in names if n and str(n) in dests})
            self.assertEqual(to[1] - {0}, set(range(2, len(pdf.pages))), "index lines")
            for i, t in enumerate(to):
                if i != 1:
                    self.assertIn(1, t, f"{name}: page {i + 1} has no link to the index")
        self.assertEqual(len(set(pages.values())), 1)

    def test_only_sample_addresses(self):
        for lang in server.GUIDES:
            with open(os.path.join(ROOT, "docs", "guide-src", lang + ".html"), encoding="utf-8") as fh:
                text = fh.read()
            self.assertLessEqual(set(re.findall(r"[\w.-]+\.ts\.net", text)), {"cctv.example.ts.net"})
            self.assertLessEqual(set(re.findall(r"\b\d+\.\d+\.\d+\.\d+\b", text)), {"192.168.0.10", "127.0.0.1"})


if __name__ == "__main__":
    unittest.main()
