"""Opt-in local model adapters. Resource text never enters a memory application's database."""
import array
import json
import math
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from .knowledge import bounded


MODEL = "qwen3-embedding:0.6b"
INSTRUCTION = "Instruct: Given a search query, retrieve relevant local knowledge passages.\nQuery: "


def endpoint():
    raw = (os.environ.get("AIHUB_LLAMA_URL") or os.environ.get("AIHUB_OLLAMA_URL", "http://127.0.0.1:11434")).rstrip("/")
    url = urlsplit(raw)
    if (url.scheme != "http" or url.hostname not in {"127.0.0.1", "::1"}
            or url.username or url.password or url.query or url.fragment or url.path):
        raise ValueError("模型接口仅支持回环 IP")
    return raw


def _available(client):
    if os.environ.get("AIHUB_LLAMA_URL"):
        sha = os.environ.get("AIHUB_LLAMA_DIGEST", "")
        if not re.fullmatch("[a-f0-9]{64}", sha):
            raise ValueError("llama.cpp 接口需要提供当前 GGUF 的 SHA256")
        r = client.get(endpoint() + "/v1/models", timeout=1.5)
        r.raise_for_status()
        if not any(m.get("id") == MODEL for m in r.json().get("data", [])):
            raise ValueError("llama.cpp 未公布指定的 Qwen Embedding 别名")
        return "llama.cpp/" + MODEL + "@" + sha
    r = client.get(endpoint() + "/api/tags", timeout=1.2)
    r.raise_for_status()
    for m in r.json().get("models", []):
        if m.get("name") == MODEL and isinstance(m.get("digest"), str) and len(m["digest"]) <= 100:
            return MODEL + "@" + m["digest"]
    raise ValueError("已运行的 Ollama 未注册所需 Qwen Embedding")


def _rerank_paths():
    exe, model = os.environ.get("AIHUB_RERANK_PYTHON", ""), os.environ.get("AIHUB_RERANK_MODEL", "")
    if not exe or not model:
        raise ValueError("本地重排解释器与模型路径未设置")
    exe, model = Path(exe), Path(model)
    if (not exe.is_absolute() or not model.is_absolute() or not exe.is_file() or
            exe.name.lower() not in {"python", "python3", "python.exe", "python3.exe"} or
            not (model / "model.safetensors").is_file()):
        raise ValueError("本地重排解释器或模型文件不可用")
    return exe, model


def model_status():
    try:
        with httpx.Client(trust_env=False, follow_redirects=False) as c:
            signature = _available(c)
        vector = {"status": "available", "signature": signature}
    except (ValueError, httpx.HTTPError, OSError) as exc:
        vector = {"status": "unavailable", "reason": type(exc).__name__}
    try:
        _rerank_paths()
        rerank = "local_files_present"
    except ValueError:
        rerank = "unconfigured"
    return {"embedding": vector, "reranker": {"status": rerank},
            "default_mode": "keyword", "model": MODEL, "memory_data_access": False}


def _embed(client, texts):
    if os.environ.get("AIHUB_LLAMA_URL"):
        r = client.post(endpoint() + "/v1/embeddings", json={"model": MODEL, "input": texts,
                        "encoding_format": "float"}, timeout=55)
        r.raise_for_status()
        records = sorted(r.json().get("data", []), key=lambda x: x["index"])
        if [r["index"] for r in records] != list(range(len(texts))):
            raise ValueError("Embedding 返回序号有误")
        vectors = [r["embedding"] for r in records]
    else:
        r = client.post(endpoint() + "/api/embed", json={"model": MODEL, "input": texts, "keep_alive": "20s",
                        "truncate": True, "options": {"num_ctx": 2048}}, timeout=55)
        r.raise_for_status()
        vectors = r.json().get("embeddings")
    if not isinstance(vectors, list) or len(vectors) != len(texts):
        raise ValueError("Embedding 返回数量有误")
    result = []
    for vector in vectors:
        if len(vector) != 1024 or not all(math.isfinite(x) for x in vector):
            raise ValueError("Embedding 返回维度或数值有误")
        norm = math.sqrt(sum(x * x for x in vector))
        if norm <= 0:
            raise ValueError("Embedding 返回零向量")
        result.append(array.array("f", (x / norm for x in vector)))
    return result


def _fill(k, client, signature, limit):
    with k.db() as db:
        pending = db.execute("""SELECT c.rowid,c.text,c.id,c.num,r.sha256,r.title FROM chunks c
            JOIN resources r ON r.id=c.id WHERE r.sha256 IS NOT NULL AND NOT EXISTS
            (SELECT 1 FROM vectors v WHERE v.chunk=c.rowid AND v.model=?) ORDER BY c.rowid LIMIT ?""",
                             (signature, limit)).fetchall()
    written = 0
    for i in range(0, len(pending), 8):
        group = pending[i:i + 8]
        vectors = _embed(client, [r["title"] + "\n" + r["text"] for r in group])
        with k.db() as db:
            db.execute("BEGIN IMMEDIATE")
            for r, v in zip(group, vectors):
                # A resource could be replaced while inference was running. Check its identity.
                match = db.execute("""SELECT 1 FROM chunks c JOIN resources r ON r.id=c.id
                    WHERE c.rowid=? AND c.id=? AND c.num=? AND r.sha256=? AND r.title=?""",
                                   (r["rowid"], r["id"], r["num"], r["sha256"], r["title"])).fetchone()
                if match:
                    db.execute("INSERT OR REPLACE INTO vectors VALUES(?,?,?)", (r["rowid"], signature, v.tobytes()))
                    written += 1
    return written


def index_embeddings(k, args):
    limit = bounded(args.get("limit"), 24, 1, 120)
    with httpx.Client(trust_env=False, follow_redirects=False) as c:
        signature = _available(c)
        count = _fill(k, c, signature, limit)
    with k.db() as db:
        count_all = db.execute("SELECT count(*) FROM chunks c JOIN resources r ON r.id=c.id WHERE r.sha256 IS NOT NULL").fetchone()[0]
        ready = db.execute("SELECT count(*) FROM vectors WHERE model=?", (signature,)).fetchone()[0]
    return {"indexed": count, "ready": ready, "total": count_all, "remaining": max(0, count_all - ready)}


def _vector_search(k, query, where, filters):
    with httpx.Client(trust_env=False, follow_redirects=False) as c:
        signature = _available(c)
        _fill(k, c, signature, 16)
        qv = _embed(c, [INSTRUCTION + query])[0]
    best = {}
    with k.db() as db:
        n = db.execute("SELECT count(*) FROM chunks c JOIN resources r ON r.id=c.id WHERE r.sha256 IS NOT NULL AND " + where, filters).fetchone()[0]
        curs = db.execute("""SELECT c.id,c.num,c.offset,c.text,v.embedding,r.sha256 FROM vectors v
            JOIN chunks c ON c.rowid=v.chunk JOIN resources r ON r.id=c.id WHERE v.model=? AND """ + where, [signature, *filters])
        seen = 0
        for row in curs:
            vector = array.array("f")
            vector.frombytes(row["embedding"])
            if len(vector) != len(qv):
                continue
            score = sum(x * y for x, y in zip(qv, vector))
            prev = best.get(row["id"])
            if not prev or prev["score"] < score:
                best[row["id"]] = {"id": row["id"], "chunk": row["num"], "offset": row["offset"],
                                     "text": row["text"], "score": score}
            seen += 1
    return sorted(best.values(), key=lambda r: -r["score"]), (f"向量已覆盖 {seen}/{n} 分块" if seen < n else "")


WORKER = """
import json,sys,torch
from sentence_transformers import CrossEncoder
request=json.load(sys.stdin)
torch.set_num_threads(3)
device='cuda' if torch.cuda.is_available() and torch.cuda.mem_get_info()[0] > 1_800_000_000 else 'cpu'
model=CrossEncoder(sys.argv[1],device=device,max_length=640,local_files_only=True,trust_remote_code=False,
    model_kwargs={'dtype':torch.float16 if device=='cuda' else torch.float32,'attn_implementation':'sdpa'})
with torch.inference_mode():
    scores=model.predict([(request['query'],t) for t in request['texts']],batch_size=2,show_progress_bar=False)
sys.stdout.write(json.dumps([float(x) for x in scores]))
"""


def _rerank(k, query, rows):
    exe, folder = _rerank_paths()
    if not rows:
        return []
    cache = k.data / "cache" / "reranker"
    cache.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "CUDA_CACHE_DISABLE": "1", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
           "HF_HOME": str(cache), "TMP": str(cache), "TEMP": str(cache), "XDG_CACHE_HOME": str(cache),
           "TORCH_HOME": str(cache), "TORCHINDUCTOR_CACHE_DIR": str(cache), "PYTHONUTF8": "1",
           "HF_HUB_DISABLE_TELEMETRY": "1", "TOKENIZERS_PARALLELISM": "false"}
    leading = rows[:16]
    with k.db() as db:
        for row in leading:
            if not row["text"]:
                chunk = db.execute("SELECT text FROM chunks WHERE id=? AND num=?", (row["id"], row["chunk"])).fetchone()
                row["text"] = chunk[0] if chunk else ""
    task = subprocess.run([str(exe), "-I", "-B", "-X", "utf8", "-c", WORKER, str(folder)],
                          input=json.dumps({"query": query, "texts": [r["text"][:1400] for r in leading]}),
                          capture_output=True, encoding="utf8", errors="replace", env=env, timeout=100,
                          cwd=cache, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if task.returncode:
        raise ValueError("本地重排器未能推理")
    scores = json.loads(task.stdout)
    if len(scores) != len(leading) or not all(math.isfinite(s) for s in scores):
        raise ValueError("重排器返回数量或数值无效")
    ranked = sorted(({**row, "score": score} for row, score in zip(leading, scores)), key=lambda r: -r["score"])
    return ranked + rows[len(leading):]


def semantic_rank(k, query, mode, where, filters, keyword):
    rows, actual, notes = keyword, "keyword", []
    if mode != "rerank":
        try:
            vector, coverage = _vector_search(k, query, where, filters)
            if coverage:
                notes.append(coverage)
            if mode in {"vector", "semantic"}:
                rows, actual = vector, "semantic"
            else:
                fusion = {}
                for ranking in (keyword, vector):
                    for i, item in enumerate(ranking):
                        entry = fusion.setdefault(item["id"], {**item, "score": 0.0})
                        entry["score"] += 1 / (61 + i)
                rows, actual = sorted(fusion.values(), key=lambda r: -r["score"]), "hybrid"
        except (OSError, ValueError, httpx.HTTPError) as exc:
            notes.append("本地 Embedding 不可用 · " + type(exc).__name__)
    if mode in {"rerank", "hybrid_rerank"}:
        try:
            rows = _rerank(k, query, rows)
            actual += "_rerank"
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            notes.append("本地重排不可用 · " + type(exc).__name__)
    return rows, actual, "；".join(notes)
