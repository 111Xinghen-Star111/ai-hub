import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from aihub.knowledge import Knowledge
from aihub import knowledge_sources as sources


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.k = Knowledge(Path(self.tmp.name))
        self.k.dispatch("add_source", {"title": "索引", "url": "https://resources.example.org/catalog.json",
                                     "kind": "index", "license": "MIT",
                                     "license_url": "https://resources.example.org/LICENSE"})
        self.source = next(i["id"] for i in self.k.dispatch("sources", {})["items"] if i["kind"] == "index")
        self.items = [{"title": "画布", "url": "https://resources.example.org/canvas.md", "type": "document"}]
        self.body = b"version one"
        self.n = 1
        self.sent = []
        self.notice = (Path(__file__).parents[1] / "aihub" / "knowledge_seed" / "AIHUB-MIT.txt").read_bytes()
        self.notice = self.notice.replace(b"AI Hub contributors", b"Example Resources contributors")

    def fetch(self, url, headers=None, **kwargs):
        self.sent.append((url, headers or {}))
        if url.endswith("/robots.txt"):
            return (200, {}, b"User-agent: *\nAllow: /\n")
        if url.endswith("/LICENSE"):
            return (200, {}, self.notice)
        if url.endswith(".json"):
            return (200, {}, json.dumps({"items": self.items}).encode())
        if url.endswith("canvas.md"):
            tag = "v" + str(self.n)
            if (headers or {}).get("If-None-Match") == tag:
                return (304, {}, b"")
            return (200, {"etag": tag}, self.body)
        raise AssertionError(url)

    def run_sync(self):
        with patch.object(sources, "_fetch", side_effect=self.fetch):
            return sources.sync_source(self.k, {"source": self.source}, background=False)

    def test_incremental_deletions_and_license(self):
        a = self.run_sync()
        self.assertEqual((a["status"], a["added"]), ("completed", 1), a)
        key = self.k.dispatch("resources", {"source": self.source})["items"][0]["id"]
        b = self.run_sync()
        self.assertEqual(b["unchanged"], 1)
        self.assertTrue(any(h.get("If-None-Match") == "v1" for u, h in self.sent))
        self.n, self.body = 2, b"version two"
        self.assertEqual(self.run_sync()["updated"], 1)
        self.items = []
        self.run_sync()
        m = self.k.dispatch("metadata", {"id": key})
        self.assertEqual(m["state"], "upstream_removed")
        self.assertTrue(m["downloaded"])
        self.assertEqual(m["license"], "MIT")
        self.assertEqual(self.k.dispatch("read", {"id": key})["content"], "version two")

    def test_unlicensed_source_and_cross_origin_stay_metadata(self):
        self.items.append({"title": "external", "url": "https://another.example.com/doc.html"})
        self.run_sync()
        m = next(i for i in self.k.dispatch("resources", {"source": self.source})["items"] if i["title"] == "external")
        self.assertFalse(m["downloaded"])
        self.assertFalse(any("another.example.com" in u for u, h in self.sent))
        with self.assertRaises(ValueError):
            self.k.dispatch("add_source", {"title": "Local", "url": "http://127.0.0.1:8888", "kind": "url"})
        with self.assertRaises(ValueError):
            self.k.dispatch("add_source", {"title": "Token", "url": "https://example.org/?token=private", "kind": "url"})

    def test_robots_unavailable_or_disallowed_blocks_content(self):
        original = self.fetch
        def block(url, headers=None, **kwargs):
            if url.endswith("robots.txt"):
                return (200, {}, b"User-agent: *\nDisallow: /canvas.md\n")
            return original(url, headers, **kwargs)
        self.fetch = block
        task = self.run_sync()
        self.assertGreater(task["failed"], 0)
        self.assertFalse(any(u.endswith("canvas.md") for u, h in self.sent))
        self.assertEqual(self.k.dispatch("resources", {"source": self.source})["items"][0]["state"], "download_failed")

    def test_modified_license_with_extra_restrictions_is_rejected(self):
        self.assertTrue(sources.mit_notice(self.notice))
        self.assertFalse(sources.mit_notice(self.notice + b"\nAll commercial use is prohibited."))

    def test_job_cancellation_and_schedule(self):
        import threading
        original, entered, release = self.fetch, threading.Event(), threading.Event()
        def delayed(url, headers=None, **kwargs):
            if url.endswith("catalog.json"):
                entered.set()
                release.wait(2)
            return original(url, headers, **kwargs)
        with patch.object(sources, "_fetch", side_effect=delayed):
            job = self.k.dispatch("sync_source", {"source": self.source})
            self.assertTrue(entered.wait(2))
            self.k.dispatch("cancel_sync", {"id": job["id"]})
            release.set()
            import time
            for _ in range(50):
                s = self.k.dispatch("sync_status", {"id": job["id"]})
                if s["status"] == "cancelled":
                    break
                time.sleep(.05)
            self.assertEqual(s["status"], "cancelled")
        out = self.k.dispatch("set_schedule", {"source": self.source, "interval_minutes": 60})
        self.assertEqual(out["interval_minutes"], 60)

    def test_local_package_offline_preview_and_dedup(self):
        ids = [self.k.dispatch("add_text", {
            "title": f"Fixture {kind}", "type": kind, "extension": ".html", "license": "MIT",
            "content": f"<article>Fixture {kind}</article>",
        })["id"] for kind in ("component", "template")]
        exported = self.k.dispatch("export_resources", {"ids": ids})
        offline = Knowledge(Path(self.tmp.name) / "offline")
        params = {"path": str(self.k.data / exported["path"])}
        with patch("socket.socket.connect", side_effect=AssertionError("network")):
            first = offline.dispatch("import_local", params)
            second = offline.dispatch("import_local", params)
            self.assertEqual((first["imported"], second["imported"], second["unchanged"]), (2, 0, 2))
            self.assertEqual([m["id"] for m in first["items"]], [m["id"] for m in second["items"]])
            resources = offline.dispatch("resources", {})
            self.assertEqual(resources["total"], 2)
            records = resources["items"]
            self.assertEqual({(m["type"], m["license"], m["source"], m["ext"]) for m in records}, {
                ("component", "MIT", "package", ".html"), ("template", "MIT", "package", ".html"),
            })
            for m in records:
                preview = offline.dispatch("preview", {"id": m["id"]})
                self.assertIn(f'<article>Fixture {m["type"]}</article>', preview["html"])
