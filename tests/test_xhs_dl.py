"""Run with: python -m unittest discover tests

A local server stands in for the API and the media host. Response shapes are the ones the live API returned on 2026-12-14.
"""
import contextlib
import csv
import io
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from xhs_dl import api, cli, files, notes

IMAGE_NOTE = "6b08f520000000002a01ebb4"
VIDEO_NOTE = "6b1de7090000000013005e54"
GONE_NOTE = "6b1de7090000000013005e55"
VIDEO = bytes(range(256)) * 4000


class Server(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def reply(self, status, body, kind="application/json", headers=()):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        state, base = self.server.state, f"http://127.0.0.1:{self.server.server_port}"
        state["calls"].append((req["action"], req["params"], self.headers["Idempotency-Key"]))
        if state["errors"]:
            status, code = state["errors"].pop(0)
            return self.reply(status, {"error": {"code": code, "message": code, "next_steps": []}})
        billing = {"billing": {"charged_usd": 0.005556}}
        url = req["params"].get("url", "")
        if req["action"] == "search":
            page = {None: 1, "t2": 2}[req["params"].get("page_token")]
            rows = [{"id": f"{page}{i}", "title": "=1+1" if i == 0 else "露营", "like_count": i} for i in range(2)]
            return self.reply(200, {"results": rows, "next_page_token": "t2" if page == 1 else None, **billing})
        if req["action"] == "video":
            return self.reply(200, {"results": {"id": VIDEO_NOTE, "video_url": base + "/v.mp4?sign=2"}, **billing})
        if GONE_NOTE in url:
            return self.reply(200, {"results": [], "empty_reason": "note_unavailable", **billing})
        if VIDEO_NOTE in url:
            return self.reply(200, {"results": {"id": VIDEO_NOTE, "title": "vlog", "is_video": True, "images": [base + "/1.heif"]}, **billing})
        images = [f"{base}/{i}.heif" for i in range(1, 17)]
        return self.reply(200, {"results": {"id": IMAGE_NOTE, "title": "t", "is_video": False, "images": images}, **billing})

    def do_GET(self):
        state, path = self.server.state, self.path.split("?")[0]
        state["gets"].append((path, self.headers.get("Range")))
        if path == "/generic.jpg":
            return self.reply(200, b"\xff\xd8\xff\xe0" + b"0" * 40, "application/octet-stream")
        if path != "/v.mp4":
            return self.reply(200, f"image {path}".encode(), "image/heif")
        start = int((self.headers.get("Range") or "bytes=0-").split("=")[1].rstrip("-"))
        if state["cut"]:  # announce the whole file, then drop the connection half way
            state["cut"] -= 1
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(len(VIDEO)))
            self.end_headers()
            self.wfile.write(VIDEO[: len(VIDEO) // 2])
            self.close_connection = True
            return None
        return self.reply(206 if start else 200, VIDEO[start:], "video/mp4")


class ToolTest(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
        self.state = self.server.state = {"calls": [], "gets": [], "errors": [], "cut": 0}
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        for patch in (mock.patch.object(api.Client.__init__, "__defaults__",
                                        ("test-key", f"http://127.0.0.1:{self.server.server_port}/api", 4, 10, lambda s: None)),
                      mock.patch.object(files.fetch, "__defaults__", (4, lambda s: None))):
            patch.start()
            self.addCleanup(patch.stop)

    def run_cli(self, *args):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = cli.main([str(a) for a in args])
        return code, err.getvalue()

    def actions(self):
        return [c[0] for c in self.state["calls"]]

    def test_image_note_keeps_every_image_in_order(self):
        code, _ = self.run_cli("download", f"https://www.xiaohongshu.com/explore/{IMAGE_NOTE}?xsec_token=a%3D", "-o", self.out)
        folder = self.out / IMAGE_NOTE
        self.assertEqual(code, 0)
        self.assertEqual([(folder / f"{i:02d}.heif").read_text() for i in range(1, 17)], [f"image /{i}.heif" for i in range(1, 17)])
        # the link is passed on unchanged, token included
        self.assertEqual(self.state["calls"][0][1]["url"], f"https://www.xiaohongshu.com/explore/{IMAGE_NOTE}?xsec_token=a%3D")

    def test_second_run_makes_no_call(self):
        self.run_cli("download", IMAGE_NOTE, "-o", self.out)
        self.state["calls"].clear()
        code, log = self.run_cli("download", IMAGE_NOTE, "-o", self.out)
        self.assertEqual((code, self.state["calls"]), (0, []))
        self.assertIn("skipped", log)

    def test_interrupted_video_continues_and_is_whole(self):
        self.state["cut"] = 1
        code, _ = self.run_cli("download", VIDEO_NOTE, "-o", self.out)
        self.assertEqual(code, 0)
        self.assertEqual((self.out / VIDEO_NOTE / "video.mp4").read_bytes(), VIDEO)
        self.assertEqual(self.state["gets"][-1], ("/v.mp4", f"bytes={len(VIDEO) // 2}-"))
        self.assertEqual(sorted(p.name for p in (self.out / VIDEO_NOTE).iterdir()), ["note.json", "video.mp4"])

    def test_failed_notes_go_to_a_file_that_can_be_run_again(self):
        links = self.out / "links.txt"
        links.write_text(f"# my list\n{GONE_NOTE}\n{IMAGE_NOTE}\n{IMAGE_NOTE}\n", encoding="utf-8")
        code, _ = self.run_cli("download", "-i", links, "-o", self.out)
        report = self.out / "failed.txt"
        self.assertEqual(code, 1)
        self.assertEqual(notes.read_targets([], str(report)), [GONE_NOTE])
        self.assertIn("note_unavailable", report.read_text(encoding="utf-8"))
        self.assertTrue((self.out / IMAGE_NOTE / "note.json").exists())

    def test_retry_repeats_the_idempotency_key(self):
        self.state["errors"] = [(503, "capacity_exhausted"), (524, "timeout")]
        code, _ = self.run_cli("download", IMAGE_NOTE, "-o", self.out)
        self.assertEqual(code, 0)
        self.assertEqual(len(self.state["calls"]), 3)
        self.assertEqual(len({c[2] for c in self.state["calls"]}), 1)

    def test_no_balance_stops_the_batch(self):
        self.state["errors"] = [(402, "insufficient_balance")] * 9
        links = [f"{i:024x}" for i in range(1, 10)]
        code, _ = self.run_cli("download", *links, "-o", self.out, "--workers", 1)
        self.assertEqual((code, len(self.state["calls"])), (1, 1))
        self.assertEqual(notes.read_targets([], str(self.out / "failed.txt")), links)

    def test_search_csv_has_all_pages_and_no_live_formula(self):
        target = self.out / "out.csv"
        code, _ = self.run_cli("search", "露营装备", "--pages", 3, "--csv", target)
        self.assertEqual((code, self.actions()), (0, ["search", "search"]))
        self.assertTrue(target.read_bytes().startswith(b"\xef\xbb\xbf"))
        with open(target, encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual([r["id"] for r in rows], ["10", "11", "20", "21"])
        self.assertEqual(rows[0]["title"], "'=1+1")

    def test_missing_key(self):
        with mock.patch.object(api.Client.__init__, "__defaults__", (None, "http://127.0.0.1:9", 0, 1, None)), \
                mock.patch.dict(os.environ, {"EVERYINFRA_API_KEY": ""}):
            code, log = self.run_cli("download", IMAGE_NOTE)
        self.assertEqual(code, 1)
        self.assertIn("https://everyinfra.com/app?", log)

    def test_generic_content_type_is_named_from_the_file_itself(self):
        # some image hosts answer application/octet-stream (note 6aa4a71600000000290183bf, 2026-12-14)
        saved = files.fetch(f"http://127.0.0.1:{self.server.server_port}/generic.jpg", self.out / "01")
        self.assertEqual(saved.name, "01.jpg")

    def test_note_links(self):
        for link in (f"https://www.xiaohongshu.com/explore/{IMAGE_NOTE}", f"https://www.xiaohongshu.com/discovery/item/{IMAGE_NOTE}?x=1",
                     f"https://www.xiaohongshu.com/user/profile/5fb1ac5e0000000001000908/{IMAGE_NOTE}?x=1", IMAGE_NOTE):
            self.assertEqual(notes.note_id(link), IMAGE_NOTE)
        self.assertIsNone(notes.note_id("http://xhslink.com/o/abc"))


if __name__ == "__main__":
    unittest.main()
