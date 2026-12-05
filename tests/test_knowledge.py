import io
import json
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from aihub.knowledge import Knowledge


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.k = Knowledge(self.base / "data")
        self.d = self.k.dispatch

    def test_search_and_offline_read(self):
        m = self.d("add_text", {"title": "页面入门", "content": "首段。\n" + "电气工程 " * 60 + " 深海蓝图 widget.refresh()",
                                 "tags": ["教程"], "project": "study"})
        with patch("socket.socket.connect", side_effect=AssertionError("network")):
            fresh = Knowledge(self.base / "data").dispatch
            for q in ("深海", "widget", "工程", "教程", "页面"):
                result = fresh("search", {"query": q, "project": "study", "limit": 1, "budget": 30})
                self.assertEqual(m["id"], result["items"][0]["id"], q)
                self.assertLessEqual(len(result["items"][0]["snippet"]), 30)
            self.assertFalse(fresh("search", {"query": "深海", "project": "other"})["items"])
            self.assertEqual(fresh("read", {"id": m["id"], "offset": 0, "limit": 3})["content"], "首段。")
            self.assertTrue(fresh("read", {"id": m["id"], "limit": 3})["truncated"])
            self.assertTrue(fresh("verify", {"id": m["id"]})["ok"])
        self.assertFalse(Path(m["local_path"]).is_absolute())

    def test_versions_difference_restore_and_deduplicate(self):
        f = self.base / "notes.md"
        f.write_text("first", encoding="utf8")
        a = self.d("import_local", {"path": str(f)})["items"][0]
        self.assertEqual(self.d("import_local", {"path": str(f)})["unchanged"], 1)
        f.write_text("second", encoding="utf8")
        b = self.d("import_local", {"path": str(f)})["items"][0]
        self.assertEqual(a["id"], b["id"])
        self.assertNotEqual(a["sha256"], b["sha256"])
        self.assertIn("+second", self.d("diff", {"id": a["id"], "from_version": 1, "to_version": 2})["diff"])
        restored = self.d("restore_version", {"id": a["id"], "version": 1})
        self.assertEqual(restored["version"], 3)
        self.assertEqual(restored["sha256"], a["sha256"])
        self.assertEqual(self.d("read", {"id": a["id"], "version": 2})["content"], "second")
        self.assertEqual(self.d("versions", {"id": a["id"]})["total"], 3)
        self.assertFalse(self.d("search", {"query": "second"})["items"])
        self.assertEqual(self.d("import_local", {"path": str(f)})["items"][0]["version"], 4)
        twin = self.d("add_text", {"title": "另一文档", "content": "second"})
        self.assertEqual(twin["local_path"], b["local_path"])
        self.assertEqual(self.d("search", {"query": "second"})["total"], 1)

    def test_zip_paths_and_batch_export(self):
        f = self.base / "extract.zip"
        with zipfile.ZipFile(f, "w") as z:
            z.writestr("ok/lesson.md", "example")
            z.writestr("../oops.txt", "no")
        with self.assertRaises(ValueError):
            self.d("import_local", {"path": str(f)})
        self.assertEqual(self.d("resources", {})["total"], 0)
        f.unlink()
        folder = self.base / "notes"
        folder.mkdir()
        (folder / "lesson.md").write_text("example", encoding="utf8")
        (folder / ".env").write_text("private", encoding="utf8")
        out = self.d("import_local", {"path": str(folder)})
        self.assertEqual(out["imported"], 1)
        key = out["items"][0]["id"]
        self.d("annotate", {"id": key, "favorite": True, "note": "Reviewed"})
        self.assertEqual(self.d("resources", {"favorite": True})["total"], 1)
        exported = self.d("export_resources", {"ids": [key]})
        p = self.k.data / exported["path"]
        with zipfile.ZipFile(p) as z:
            self.assertIn("manifest.json", z.namelist())
            self.assertNotIn(str(self.base), z.read("manifest.json").decode())
        k2 = Knowledge(self.base / "restored")
        result = k2.dispatch("import_local", {"path": str(p)})
        self.assertEqual(result["items"][0]["title"], "lesson")
        self.assertTrue(result["items"][0]["favorite"])

    def test_html_preview_isolated_and_dependencies(self):
        m = self.d("add_text", {"title": "卡片", "type": "component", "extension": ".html", "content":
                    '<style>.card{padding:8px}</style><article class="card">News</article><script>x()</script>'
                    '<meta http-equiv="refresh" content="0;url=https://example.org/"><iframe srcdoc="bad"></iframe>'
                    '<a href="https://example.org/go">Go</a><img src="https://example.org/pic.png" onerror="fetch(1)">'})
        preview = self.d("preview", {"id": m["id"]})
        self.assertEqual(preview["kind"], "html")
        self.assertIn("Content-Security-Policy", preview["html"])
        self.assertIn("News", preview["html"])
        for bad in ("<script", "onerror", "https://example.org", "<iframe", 'http-equiv="refresh"'):
            self.assertNotIn(bad, preview["html"])
        self.assertTrue(preview["external_dependencies"])

    def test_invalid_id_secret_and_local_import_policy(self):
        for key in ("../../database", "bogus"):
            with self.assertRaises((ValueError, KeyError)):
                self.d("read", {"id": key})
        f = self.base / ".env"
        f.write_text("TOKEN=example", encoding="utf8")
        with self.assertRaises(ValueError):
            self.d("import_local", {"path": str(f)})
        m = self.d("add_text", {"title": "说明", "content": 'api_key = "demo_secret_0123456789012345"'})
        self.assertNotIn("demo_secret", self.d("read", {"id": m["id"]})["content"])
        self.assertEqual(self.d("metadata", {"id": m["id"]})["client_loaded"], "unknown")

    def test_model_unavailable_degrades_to_keyword_and_refuses_nonlocal(self):
        self.d("add_text", {"title": "样本", "content": "深海蓝图"})
        with patch.dict("os.environ", {"AIHUB_OLLAMA_URL": "https://outside.invalid:11434"}):
            result = self.d("search", {"query": "深海", "mode": "hybrid_rerank"})
        self.assertEqual(result["mode"], "keyword")
        self.assertTrue(result["fallback_reason"])
        self.assertEqual(result["total"], 1)

    def test_preferences_apply_before_pagination_and_choose_duplicate(self):
        for i in range(5):
            self.d("add_text", {"title": "widget " * 3 + str(i), "content": "widget " * (i+2),
                                "category": "普通", "tags": ["x"]})
        f = self.base / "last.md"
        f.write_text("描述 widgets；这里也有 widget。", encoding="utf8")
        z = self.d("import_local", {"path": str(f), "tags": ["优选"], "category": "设计"})["items"][0]
        self.d("add_text", {"title": "widget duplicate", "content": f.read_text(encoding="utf8")})
        self.d("add_text", {"title": "无关", "content": "水动力", "tags": ["优选"]})
        for extra in [{"priority_sources": ["local"]}, {"priority_tags": ["优选"]}, {"priority_categories": ["设计"]}]:
            a = self.d("search", {"query": "widget", "limit": 1, **extra})
            self.assertEqual(a["items"][0]["id"], z["id"])
            self.assertIn("widget", a["items"][0]["snippet"])
            self.assertEqual(a["total"], 6)
            b = self.d("search", {"query": "widget", "limit": 1, "offset": 1, **extra})
            self.assertNotEqual(b["items"][0]["id"], z["id"])
        first = self.d("search", {"query": "widget"})["items"]
        second = self.d("search", {"query": "widget", "priority_sources": []})["items"]
        self.assertEqual(first, second)

    def test_future_database_schema_is_not_downgraded(self):
        import sqlite3
        with self.k.db() as db:
            db.execute("PRAGMA user_version=99")
        with self.assertRaises(ValueError):
            Knowledge(self.k.data)
        import contextlib
        with contextlib.closing(sqlite3.connect(self.k.db_path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 99)

    def test_export_import_license_attribution_and_tampering(self):
        notice = (Path(__file__).parents[1] / "aihub" / "knowledge_seed" / "AIHUB-MIT.txt").read_bytes()
        source_url = "https://example.org/fixture/SKILL.md"
        m, _ = self.k.save(source_url, {
            "title": "Fixture skill", "type": "skill", "source": "example-library", "source_url": source_url,
            "author": "AI Hub contributors", "license": "MIT", "license_url": "https://example.org/fixture/LICENSE",
            "notice_sha256": self.k.write_blob(notice), "filename": "SKILL.md",
        }, b"# Fixture skill\n\nSummarize a local document.")
        result = self.d("export_resources", {"ids": [m["id"]]})
        source = self.k.data / result["path"]
        target = Knowledge(self.base / "imported")
        imported = target.import_local({"path": str(source)})["items"][0]
        for key in ("author", "license", "license_url", "source_url", "sha256", "notice_sha256"):
            self.assertEqual(m[key], imported[key])
        self.assertEqual(imported["original_source"], m["source"])
        self.assertEqual(imported["original_id"], m["id"])
        self.assertEqual(target.load_blob(imported["notice_sha256"]), notice)
        self.assertEqual(target.read({"id": imported["id"]})["content"], "# Fixture skill\n\nSummarize a local document.")
        for prefix, message in (("licenses/", "资源包许可校验失败"), ("blobs/", "资源包正文校验失败")):
            tampered = self.base / "tampered.zip"
            with zipfile.ZipFile(source) as z, zipfile.ZipFile(tampered, "w") as out:
                for name in z.namelist():
                    out.writestr(name, b"changed" if name.startswith(prefix) else z.read(name))
            with self.assertRaisesRegex(ValueError, message):
                target.import_local({"path": str(tampered)})
        tampered = self.base / "forged.zip"
        with zipfile.ZipFile(source) as z, zipfile.ZipFile(tampered, "w") as out:
            for name in z.namelist():
                body = z.read(name)
                if name == "manifest.json":
                    manifest = json.loads(body)
                    manifest["publication"] = "dachuiai-2026-12-03"
                    body = json.dumps(manifest).encode()
                out.writestr(name, body)
        with self.assertRaisesRegex(ValueError, "官方离线包的清单指纹不符"):
            target.import_local({"path": str(tampered)})

    def test_integrity_detects_modified_blob_and_blocks_restore(self):
        m = self.d("add_text", {"title": "文档", "content": "correct"})
        (self.k.data / m["local_path"]).write_text("tampered", encoding="utf8")
        self.assertFalse(self.d("verify", {"id": m["id"]})["ok"])
        with self.assertRaises(ValueError):
            self.d("read", {"id": m["id"]})

    def test_markdown_heading_and_source_are_not_commands(self):
        m = self.d("add_text", {"title": "格式", "content": "# 文章\n\n**正文**\n\n<script>execute()</script>"})
        p = self.d("preview", {"id": m["id"]})["html"]
        self.assertIn("<h1>文章</h1>", p)
        self.assertNotIn("<script>", p)
        self.assertEqual([(row["id"], row["resource_count"]) for row in self.d("sources", {})["items"]],
                         [("manual", 1)])

    def test_archive_links_windows_devices_and_binary_secret_files(self):
        for name in (r"..\out.md", "NUL.txt", "C:/out.md", "x.md:secret", "sub/.git/config"):
            f = self.base / "bad.zip"
            with zipfile.ZipFile(f, "w") as z:
                z.writestr(name, "x")
            with self.assertRaises(ValueError, msg=name):
                self.d("import_local", {"path": str(f)})
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as z:
            z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>hello 检索</w:t></w:r></w:p></w:document>')
        f = self.base / "real.docx"
        f.write_bytes(data.getvalue())
        out = self.d("import_local", {"path": str(f)})
        self.assertIn("hello 检索", self.d("read", {"id": out["items"][0]["id"]})["content"])
