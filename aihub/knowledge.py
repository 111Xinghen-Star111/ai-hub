"""Local, portable knowledge repository. Public operations are enumerated in dispatch."""
import contextlib
import difflib
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from . import knowledge_content as content


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def dumps(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def bounded(value, default, minimum, maximum):
    if value is None:
        return default
    if isinstance(value, bool):
        raise ValueError("需要整数")
    return max(minimum, min(int(value), maximum))


def ident(value):
    if not isinstance(value, str) or not re.fullmatch("[a-f0-9]{32}", value):
        raise ValueError("资源或任务 ID 无效")
    return value


def short(value, size):
    return content.redact(str(value or ""))[:size].strip()


def labels(items):
    if isinstance(items, str):
        items = [s.strip() for s in items.split(",")]
    if not isinstance(items, list):
        raise ValueError("标签或依赖应为数组")
    return list(dict.fromkeys(short(t, 120) for t in items[:60] if t))


def words(s):
    output = []
    for txt in re.findall(r"[\u3400-\u9fff]+|[^\W_]+", s.casefold()):
        # ASCII + CJK can be adjacent inside a unicode word.
        for word in re.findall(r"[\u3400-\u9fff]+|[^\u3400-\u9fff]+", txt):
            if "\u3400" <= word[0] <= "\u9fff":
                output.extend("单" + c for c in word)
                output.extend("双" + word[i:i + 2] for i in range(len(word) - 1))
            else:
                output.append(word)
    return output


SCHEMA = """
CREATE TABLE IF NOT EXISTS resources(
 id TEXT PRIMARY KEY, origin TEXT UNIQUE NOT NULL, title TEXT NOT NULL, type TEXT NOT NULL,
 source TEXT NOT NULL, source_url TEXT NOT NULL, category TEXT NOT NULL, project TEXT NOT NULL,
 tags TEXT NOT NULL, description TEXT NOT NULL, details TEXT NOT NULL, version INTEGER NOT NULL,
 sha256 TEXT, ext TEXT NOT NULL, size INTEGER NOT NULL, favorite INTEGER NOT NULL DEFAULT 0,
 note TEXT NOT NULL DEFAULT '', state TEXT NOT NULL, created_at TEXT NOT NULL,
 updated_at TEXT NOT NULL, downloaded_at TEXT, last_opened_at TEXT, last_checked_at TEXT);
CREATE INDEX IF NOT EXISTS resources_source ON resources(source,type);
CREATE TABLE IF NOT EXISTS versions(
 id TEXT NOT NULL, version INTEGER NOT NULL, sha256 TEXT, ext TEXT NOT NULL, size INTEGER,
 details TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(id,version));
CREATE TABLE IF NOT EXISTS chunks(rowid INTEGER PRIMARY KEY,id TEXT NOT NULL,num INTEGER NOT NULL,
 offset INTEGER NOT NULL,text TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS chunks_id ON chunks(id);
CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5(title,tokens, tokenize='unicode61');
CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY,title TEXT,url TEXT,kind TEXT,license TEXT,
 license_url TEXT,policy TEXT,interval_minutes INTEGER DEFAULT 0,last_sync_at TEXT,last_attempt_at TEXT);
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,source TEXT NOT NULL,status TEXT NOT NULL,
 total INTEGER DEFAULT 0,processed INTEGER DEFAULT 0,added INTEGER DEFAULT 0,updated INTEGER DEFAULT 0,
 unchanged INTEGER DEFAULT 0,failed INTEGER DEFAULT 0,cancel INTEGER DEFAULT 0,
 errors TEXT DEFAULT '[]',created_at TEXT,updated_at TEXT);
CREATE TABLE IF NOT EXISTS remote(id TEXT PRIMARY KEY,etag TEXT,last_modified TEXT);
CREATE TABLE IF NOT EXISTS vectors(chunk INTEGER,model TEXT,embedding BLOB,PRIMARY KEY(chunk,model));
"""


class Knowledge:
    def __init__(self, data: Path):
        self.data = Path(data).resolve()
        self.blobs = self.data / "knowledge" / "blobs"
        self.blobs.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data / "database" / "knowledge.sqlite3"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            if db.execute("PRAGMA user_version").fetchone()[0] > 1:
                raise ValueError("此知识数据库由更新版本创建，请使用匹配的 AI Hub")
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
            db.execute("PRAGMA user_version=1")

    @contextlib.contextmanager
    def db(self):
        db = sqlite3.connect(self.db_path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def dispatch(self, action: str, args: dict):
        if not isinstance(args, dict):
            raise ValueError("参数应为 JSON 对象")
        if action in {"sources", "add_source", "sync_source", "sync_status", "cancel_sync",
                      "set_schedule", "run_due", "check_links"}:
            from . import knowledge_sources
            return getattr(knowledge_sources, action)(self, args)
        if action in {"repository_scan", "repository_import"}:
            from . import knowledge_repositories
            return getattr(knowledge_repositories, action)(self, args)
        if action in {"model_status", "index_embeddings"}:
            from .knowledge_models import index_embeddings, model_status
            return model_status() if action == "model_status" else index_embeddings(self, args)
        if action in {"resources", "search", "read", "metadata", "dependencies", "preview", "versions",
                      "diff", "restore_version", "verify", "import_local", "add_text", "annotate",
                      "export_resources", "install_seed"}:
            result = getattr(self, action)(args)
            if args.get("skill_purpose") is True and action in {"metadata", "resources", "search"}:
                items = [result] if action == "metadata" else result["items"]
                skills = [item for item in items if item["type"] == "skill" and item.get("sha256")]
                if skills:
                    purposes = self.skill_purposes()
                    for item in skills:
                        if purpose := purposes.get(item["sha256"]):
                            item["description_zh"] = purpose
            return result
        raise ValueError("未知知识库操作")

    def skill_purposes(self):
        with self.db() as db:
            rows = db.execute("""SELECT original.sha256, translation.description
                FROM resources translation JOIN json_each(translation.tags) tag
                JOIN resources original ON original.id=substr(tag.value, 10)
                WHERE translation.source='skill-translation' AND translation.sha256 IS NOT NULL
                AND tag.value LIKE 'original:%' AND original.type='skill'
                AND original.sha256=json_extract(translation.details, '$.upstream_version')
                ORDER BY translation.updated_at DESC, translation.id""")
            purposes = {}
            for sha, description in rows:
                if re.search(r"[\u3400-\u9fff]", description):
                    purposes.setdefault(sha, description)
            return purposes

    def blob_path(self, sha):
        if not re.fullmatch("[a-f0-9]{64}", sha or ""):
            raise ValueError("内容哈希无效")
        path = self.blobs / sha[:2] / sha
        if not path.resolve().is_relative_to((self.data / "knowledge").resolve()):
            raise ValueError("内容路径越界")
        return path

    def write_blob(self, raw):
        sha = digest(raw)
        p = self.blob_path(sha)
        if p.is_file():
            if p.stat().st_size == len(raw) and digest(p.read_bytes()) == sha:
                return sha
            raise ValueError("已有存储文件校验失败")
        p.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=p.parent, prefix=".new-", delete=False) as f:
            temp = Path(f.name)
            try:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
            except BaseException:
                f.close()
                temp.unlink(missing_ok=True)
                raise
        try:
            os.replace(temp, p)
        finally:
            temp.unlink(missing_ok=True)
        return sha

    def load_blob(self, sha):
        p = self.blob_path(sha)
        if not p.is_file() or p.stat().st_size > content.MAX_FILE:
            raise ValueError("内容文件不存在或大小异常")
        raw = p.read_bytes()
        if digest(raw) != sha:
            raise ValueError("内容 SHA256 校验失败")
        return raw

    def as_meta(self, row):
        out = dict(row)
        out.pop("origin", None)
        out.update(json.loads(out.pop("details")))
        for key, default in (("dependencies", []), ("compatibility", ""), ("license", "unknown"),
                             ("license_url", ""), ("notice_sha256", None)):
            out.setdefault(key, default)
        out["tags"] = json.loads(out["tags"])
        out["favorite"] = bool(out["favorite"])
        sha = out.get("sha256")
        out["downloaded"] = sha is not None
        out["local_path"] = self.blob_path(sha).relative_to(self.data).as_posix() if sha else None
        out["client_loaded"] = "unknown"
        out["enabled"] = None
        out["install_refs"] = []
        return out

    def _row(self, db, key):
        row = db.execute("SELECT * FROM resources WHERE id=?", (ident(key),)).fetchone()
        if not row:
            raise ValueError("未找到资源")
        return row

    def index(self, db, key, meta, body):
        db.execute("DELETE FROM vectors WHERE chunk IN (SELECT rowid FROM chunks WHERE id=?)", (key,))
        db.execute("DELETE FROM search_fts WHERE rowid IN (SELECT rowid FROM chunks WHERE id=?)", (key,))
        db.execute("DELETE FROM chunks WHERE id=?", (key,))
        header = " ".join(words(" ".join([meta["title"], meta["category"], meta["description"],
                                         meta.get("filename", ""), *meta["tags"]])))
        for number, offset in enumerate(range(0, max(1, len(body)), 1050)):
            chunk = body[offset:offset + 1200]
            rid = db.execute("INSERT INTO chunks(id,num,offset,text) VALUES(?,?,?,?)",
                             (key, number, offset, chunk)).lastrowid
            db.execute("INSERT INTO search_fts(rowid,title,tokens) VALUES(?,?,?)",
                       (rid, header, " ".join(words(chunk))))
            if offset + 1200 >= len(body):
                break

    def save(self, origin, meta, raw=None, *, force=False, keep=False):
        key = uuid.uuid5(uuid.NAMESPACE_URL, origin).hex
        ext = str(meta.get("ext", ".md")).lower()
        body, sha, size = "", None, 0
        if raw is not None:
            raw, body = content.extract(raw, ext)
            sha, size = self.write_blob(raw), len(raw)
        facts = {
            "author": short(meta.get("author"), 160), "license": short(meta.get("license") or "unknown", 100),
            "license_url": short(meta.get("license_url"), 1000), "notice_sha256": meta.get("notice_sha256"),
            "filename": short(meta.get("filename"), 220), "dependencies": labels(meta.get("dependencies", [])),
            "compatibility": short(meta.get("compatibility"), 350), "upstream_version": short(meta.get("upstream_version"), 200),
            "upstream_updated_at": short(meta.get("upstream_updated_at"), 100),
        }
        for field in ("original_id", "original_source"):
            if meta.get(field):
                facts[field] = short(meta[field], 170)
        if facts["notice_sha256"]:
            self.blob_path(facts["notice_sha256"])
        title = short(meta.get("title"), 240)
        if not title:
            raise ValueError("资源标题不能为空")
        stamp = now()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT * FROM resources WHERE id=?", (key,)).fetchone()
            if keep and old:
                return self.as_meta(old), "unchanged"
            if old and raw is None and old["sha256"]:
                # A source changing its policy never destroys an earlier authorized download.
                db.execute("UPDATE resources SET state='retained',last_checked_at=? WHERE id=?", (stamp, key))
                return self.as_meta(self._row(db, key)), "unchanged"
            tag_list = labels(meta.get("tags", json.loads(old["tags"]) if old else []))
            category = short(meta.get("category", old["category"] if old else ""), 120)
            project = short(meta.get("project", old["project"] if old else ""), 140)
            description = short(meta.get("description") or "", 700)
            typ = content.infer_type(facts["filename"] or "document" + ext, meta.get("type"))
            source = short(meta.get("source") or "local", 170)
            url = short(meta.get("source_url"), 1200)
            state = "downloaded" if sha else "metadata_only"
            if old and old["sha256"] == sha and old["details"] == dumps(facts) and old["title"] == title and not force:
                if (old["description"], old["category"], old["tags"], old["project"], old["type"]) != (
                        description, category, dumps(tag_list), project, typ):
                    db.execute("UPDATE resources SET description=?,category=?,tags=?,project=?,type=?,updated_at=? WHERE id=?",
                               (description, category, dumps(tag_list), project, typ, stamp, key))
                    self.index(db, key, self.as_meta(self._row(db, key)), body)
                db.execute("UPDATE resources SET state=?,last_checked_at=? WHERE id=?", (state, stamp, key))
                return self.as_meta(self._row(db, key)), "unchanged"
            ver = (old["version"] + 1) if old else 1
            db.execute("""INSERT INTO resources(id,origin,title,type,source,source_url,category,project,tags,
                description,details,version,sha256,ext,size,state,created_at,updated_at,downloaded_at,last_checked_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                title=excluded.title,type=excluded.type,source=excluded.source,source_url=excluded.source_url,
                category=excluded.category,project=excluded.project,tags=excluded.tags,description=excluded.description,
                details=excluded.details,version=excluded.version,sha256=excluded.sha256,ext=excluded.ext,
                size=excluded.size,state=excluded.state,updated_at=excluded.updated_at,
                downloaded_at=excluded.downloaded_at,last_checked_at=excluded.last_checked_at""",
                (key, origin, title, typ, source, url, category, project, dumps(tag_list), description,
                 dumps(facts), ver, sha, ext, size, state, stamp, stamp, stamp if sha else None, stamp))
            row = self.as_meta(self._row(db, key))
            db.execute("INSERT INTO versions VALUES(?,?,?,?,?,?,?)",
                       (key, ver, sha, ext, size, dumps(row), stamp))
            self.index(db, key, row, body)
        return row, "updated" if old else "added"

    def metadata(self, args):
        with self.db() as db:
            return self.as_meta(self._row(db, args.get("id")))

    def dependencies(self, args):
        m = self.metadata(args)
        return {k: m[k] for k in ("id", "dependencies", "compatibility")}

    def _version(self, args, mark=False):
        with self.db() as db:
            m = self.as_meta(self._row(db, args.get("id")))
            if args.get("version") is not None and int(args["version"]) != m["version"]:
                v = db.execute("SELECT details FROM versions WHERE id=? AND version=?",
                               (m["id"], int(args["version"]))).fetchone()
                if not v:
                    raise ValueError("资源版本不存在")
                m = json.loads(v[0])
            if mark:
                db.execute("UPDATE resources SET last_opened_at=? WHERE id=?", (now(), m["id"]))
        return m

    def _contents(self, args, mark=False):
        m = self._version(args, mark)
        if not m["sha256"]:
            return m, None, ""
        raw = self.load_blob(m["sha256"])
        return m, raw, content.extract(raw, m["ext"])[1]

    def read(self, args):
        m, _, body = self._contents(args, mark=True)
        offset, limit = bounded(args.get("offset"), 0, 0, content.MAX_TEXT), bounded(args.get("limit"), 6000, 1, 64000)
        return {"resource": m, "content": body[offset:offset + limit], "offset": offset,
                "total": len(body), "truncated": offset + limit < len(body)}

    def preview(self, args):
        m, raw, text = self._contents(args, mark=True)
        result = content.preview(raw, m["ext"], text, int(args.get("page", 1))) if raw is not None else {"kind": "link"}
        result.setdefault("external_dependencies", [])
        result.update(resource=m)
        return result

    def _filter(self, args):
        sql, values = [], []
        for field in ("type", "source", "category", "project", "version"):
            if args.get(field) not in (None, ""):
                sql.append("r." + field + "=?")
                values.append(args[field])
        if args.get("tag"):
            sql.append("EXISTS(SELECT 1 FROM json_each(r.tags) WHERE value=?)")
            values.append(args["tag"])
        if args.get("favorite"):
            sql.append("r.favorite=1")
        if args.get("recent"):
            sql.append("r.last_opened_at IS NOT NULL")
        if args.get("code_only"):
            sql.append("r.type IN ('code','template','component','skill','mcp')")
        return " AND ".join(sql) or "1", values

    def resources(self, args):
        where, params = self._filter(args)
        limit, offset = bounded(args.get("limit"), 50, 1, 200), bounded(args.get("offset"), 0, 0, 10_000_000)
        order = "last_opened_at" if args.get("recent") else "updated_at"
        with self.db() as db:
            n = db.execute("SELECT count(*) FROM resources r WHERE " + where, params).fetchone()[0]
            rows = db.execute("SELECT * FROM resources r WHERE " + where + " ORDER BY " + order
                              + " DESC, id LIMIT ? OFFSET ?", [*params, limit, offset])
            return {"items": [self.as_meta(r) for r in rows], "total": n, "limit": limit, "offset": offset}

    def search(self, args):
        query = str(args.get("query", "")).strip()
        if not query or len(query) > 512:
            raise ValueError("关键词须为 1–512 字符")
        mode = args.get("mode", "keyword")
        if mode not in {"keyword", "semantic", "vector", "hybrid", "rerank", "hybrid_rerank"}:
            raise ValueError("未知检索模式")
        terms = list(dict.fromkeys(words(query)))[:64]
        where, filters = self._filter(args)
        limit, offset = bounded(args.get("limit", args.get("top_k")), 10, 1, 100), bounded(args.get("offset"), 0, 0, 10000)
        budget = bounded(args.get("budget", args.get("context_budget")), 1800, 1, 30000)
        fts = " AND ".join('"' + term.replace('"', '""') + '"' for term in terms)
        ranked = []
        if fts:
            with self.db() as db:
                curs = db.execute("""SELECT c.id,c.num,c.offset,f.rank
                    FROM search_fts f JOIN chunks c ON c.rowid=f.rowid JOIN resources r ON r.id=c.id
                    WHERE search_fts MATCH ? AND """ + where + " ORDER BY f.rank,c.id,c.num",
                                  [fts, *filters])
                seen = set()
                for row in curs:
                    if row["id"] in seen:
                        continue
                    seen.add(row["id"])
                    ranked.append({"id": row["id"], "chunk": row["num"], "offset": row["offset"],
                                   "text": "", "score": -row["rank"]})
        actual, reason = "keyword", ""
        if mode != "keyword":
            from .knowledge_models import semantic_rank
            ranked, actual, reason = semantic_rank(self, query, mode, where, filters, ranked)
        selected, consumed = [], 0
        with self.db() as db:
            extras = [set(labels(args.get(k) or [])) for k in
                      ("priority_sources", "priority_categories", "priority_tags")]
            info = {r["id"]: r for r in db.execute("SELECT r.id,r.source,r.category,r.tags,r.sha256 FROM resources r WHERE " + where, filters)}
            ranked = [row for row in ranked if row["id"] in info]
            if any(extras):
                wanted_sources, wanted_categories, wanted_tags = extras
                def preference(row):
                    meta = info[row["id"]]
                    return (int(meta["source"] in wanted_sources) + int(meta["category"] in wanted_categories)
                            + int(bool(wanted_tags.intersection(json.loads(meta["tags"])))))
                ranked.sort(key=preference, reverse=True)
            unique, seen = [], set()
            for row in ranked:
                group = info[row["id"]]["sha256"] or row["id"]
                if group not in seen:
                    unique.append(row)
                    seen.add(group)
            total = len(unique)
            for row in unique[offset:offset + limit]:
                m = self.as_meta(self._row(db, row["id"]))
                chunk = db.execute("SELECT text FROM chunks WHERE id=? AND num=?",
                                   (row["id"], row["chunk"])).fetchone() if not row["text"] else None
                excerpt = row["text"] or (chunk[0] if chunk else "") or m["description"] or m["title"]
                lines = [query.casefold(), *re.findall(r"[\u3400-\u9fff]+|[A-Za-z0-9]+", query.casefold())]
                position = next((p for v in lines if (p := excerpt.casefold().find(v)) >= 0), 0)
                count = min(420, max(0, budget - consumed))
                begin = max(0, position - min(65, count // 3))
                snippet = excerpt[begin:begin + count]
                if not snippet and consumed >= budget:
                    break
                consumed += len(snippet)
                m.update(snippet=snippet, score=round(row["score"], 8), chunk=row["chunk"],
                         chunk_offset=row["offset"], citation=m["source_url"] or ("resource:" + m["id"]))
                selected.append(m)
        return {"items": selected, "total": total, "limit": limit, "offset": offset,
                "mode": actual, "requested_mode": mode, "fallback_reason": reason, "snippet_chars": consumed}

    def add_text(self, args):
        if not isinstance(args.get("content"), str):
            raise ValueError("需要文本正文")
        existing = {}
        if args.get("id"):
            with self.db() as db:
                rawrow = self._row(db, args["id"])
                existing = self.as_meta(rawrow)
                if existing["source"] != "manual":
                    raise ValueError("只能直接编辑手动新增的正文")
                origin = rawrow["origin"]
        else:
            origin = "manual:" + uuid.uuid4().hex
        ext = str(args.get("extension") or existing.get("ext") or ".md").lower()
        ext = ext if ext.startswith(".") else "." + ext
        if ext not in content.TEXT:
            raise ValueError("不支持的文本后缀")
        allowed = ("title", "type", "category", "tags", "project", "description", "author", "license", "dependencies")
        m = {**existing, **{k: args[k] for k in allowed if k in args}, "source": "manual",
             "ext": ext, "filename": short(args.get("title") or existing.get("title") or "资源", 180) + ext}
        return self.save(origin, m, args["content"].encode())[0]

    def annotate(self, args):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            m = self.as_meta(self._row(db, args.get("id")))
            for k in ("note", "tags", "category", "favorite"):
                if k in args:
                    m[k] = (labels(args[k]) if k == "tags" else bool(args[k]) if k == "favorite"
                            else short(args[k], 5000 if k == "note" else 120))
            db.execute("UPDATE resources SET tags=?,note=?,category=?,favorite=? WHERE id=?",
                       (dumps(m["tags"]), m["note"], m["category"], m["favorite"], m["id"]))
            if "tags" in args or "category" in args:
                body = content.extract(self.load_blob(m["sha256"]), m["ext"])[1] if m["sha256"] else ""
                self.index(db, m["id"], m, body)
            return m

    def versions(self, args):
        m = self.metadata(args)
        with self.db() as db:
            lst = [dict(r) for r in db.execute("SELECT version,sha256,ext,size,created_at FROM versions"
                   " WHERE id=? ORDER BY version DESC", (m["id"],))]
        return {"items": lst, "total": len(lst)}

    def diff(self, args):
        a = self._contents({"id": args["id"], "version": args["from_version"]})[2]
        b = self._contents({"id": args["id"], "version": args["to_version"]})[2]
        lines = difflib.unified_diff(a.splitlines(), b.splitlines(), fromfile=str(args["from_version"]),
                                     tofile=str(args["to_version"]), lineterm="")
        text = "\n".join(lines)
        return {"diff": text[:60000], "truncated": len(text) > 60000}

    def restore_version(self, args):
        m, raw, _ = self._contents(args)
        if raw is None:
            raise ValueError("所选版本没有可恢复的本地正文")
        with self.db() as db:
            cur = self._row(db, m["id"])
        m.update(tags=json.loads(cur["tags"]), category=cur["category"], project=cur["project"])
        return self.save(cur["origin"], m, raw, force=True)[0]

    def verify(self, args):
        issues, checked = [], 0
        with self.db() as db:
            if args.get("id"):
                self._row(db, args["id"])
            where, vals = (" WHERE id=?", (args["id"],)) if args.get("id") else ("", ())
            for row in db.execute("SELECT id,sha256,details FROM versions" + where, vals):
                for sha in (row["sha256"], json.loads(row["details"]).get("notice_sha256")):
                    if sha:
                        checked += 1
                        try:
                            self.load_blob(sha)
                        except (ValueError, OSError) as e:
                            issues.append({"id": row["id"], "sha256": sha, "reason": str(e)})
        return {"ok": not issues, "checked": checked, "issues": issues[:100], "error_count": len(issues)}

    def import_local(self, args):
        from .knowledge_import import import_local
        return import_local(self, args)

    def export_resources(self, args):
        from .knowledge_import import export_resources
        return export_resources(self, args)

    def install_seed(self, args):
        from .knowledge_import import install_seed
        return install_seed(self, args)
