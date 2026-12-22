"""Meaning search: turns text into vectors on the CPU and keeps them in Qdrant.

Qdrant holds vectors and record ids, never text. It can be deleted at any time; this file rebuilds it.
"""
import hashlib, logging, threading, time, uuid
from pathlib import Path

import httpx, numpy as np

from memory.store import LIVE_TEXT, live_text

log = logging.getLogger("jarvis")
COLLECTION = {"thought_seeds": "ideas", "principles": "principles", "messages": "sessions"}
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "      # what this model was trained with
CHECK_EVERY = 24 * 3600


def chunks(text, size=900, overlap=150):
    """Pieces of about 200 tokens, cut at spaces. Most notes are a single piece."""
    out, start = [], 0
    while True:
        end = len(text) if len(text) - start <= size else max(text.rfind(" ", start + size // 2, start + size), start + size // 2)
        out.append(text[start:end].strip())
        if end == len(text):
            return out
        start = end - overlap


class Embedder:
    def __init__(self, folder, max_tokens=512, threads=4):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        # The enable_* form works on tokenizers 0.x and 1.x alike; faster-whisper needs the 0.x line.
        self.tokenizer = Tokenizer.from_file(str(Path(folder) / "tokenizer.json"))
        if hasattr(self.tokenizer, "compile"):
            self.tokenizer = self.tokenizer.compile()
        self.tokenizer.enable_truncation(max_tokens)
        self.tokenizer.enable_padding()
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        self.session = ort.InferenceSession(str(Path(folder) / "model.onnx"), options, providers=["CPUExecutionProvider"])

    def __call__(self, texts):
        """One vector per text, 16 texts at a time so that a very long note cannot fill the memory."""
        return [v for i in range(0, len(texts), 16) for v in self._batch(texts[i:i + 16])]

    def _batch(self, texts):
        batch = self.tokenizer.encode_batch(texts)
        feed = {"input_ids": [e.ids for e in batch], "attention_mask": [e.attention_mask for e in batch],
                "token_type_ids": [e.type_ids for e in batch]}
        out = self.session.run(None, {k: np.array(v, dtype=np.int64) for k, v in feed.items()})[0][:, 0]
        return (out / np.linalg.norm(out, axis=1, keepdims=True)).tolist()


class Index:
    def __init__(self, vault, embed, model_name, dim, url, api_key):
        self.vault, self.embed, self.model_name, self.dim = vault, embed, model_name, dim
        self.http = httpx.Client(base_url=url, headers={"api-key": api_key}, timeout=10, trust_env=False)
        self.dirty, self.ready, self.checked_at, self.down_until = set(), False, None, 0
        self.lock, self.wake, self.stopping = threading.Lock(), threading.Event(), False

    # ----- Qdrant calls -----
    def _call(self, method, path, **body):
        r = self.http.request(method, path, json=body or None)
        r.raise_for_status()
        return r.json()["result"]

    def _collections(self):
        for name in COLLECTION.values():
            r = self.http.get(f"/collections/{name}")
            if r.status_code == 200 and r.json()["result"]["config"]["params"]["vectors"]["size"] == self.dim:
                continue
            if r.status_code == 200:
                self._call("DELETE", f"/collections/{name}")            # another embedding model: start again
            elif r.status_code != 404:
                r.raise_for_status()
            self._call("PUT", f"/collections/{name}", vectors={"size": self.dim, "distance": "Cosine"})
        self.ready = True

    def _stored_ids(self, name):
        found, offset = set(), None
        while True:
            page = self._call("POST", f"/collections/{name}/points/scroll", limit=1000, with_payload=False, with_vector=False,
                              **({"offset": offset} if offset else {}))
            found |= {p["id"] for p in page["points"]}
            offset = page.get("next_page_offset")
            if not offset:
                return found

    # ----- search -----
    def search(self, vector, entity, limit, floor):
        """[(record id, best piece of its text, similarity)]. Raises httpx.HTTPError when Qdrant is unavailable."""
        if time.monotonic() < self.down_until:
            raise httpx.ConnectError("Qdrant did not answer a moment ago")
        try:
            points = self.http.post(f"/collections/{COLLECTION[entity]}/points/query", timeout=1.5, json={
                "query": vector, "limit": limit, "score_threshold": floor, "with_payload": True}).raise_for_status()
        except httpx.HTTPError:
            self.down_until = time.monotonic() + 15             # do not make every message wait for a dead server
            raise
        return [(p["payload"]["id"], p["payload"]["chunk"], p["score"]) for p in points.json()["result"]["points"]]

    # ----- keeping Qdrant equal to the database -----
    def mark(self, entity, record_id):
        """Call after a write is saved. The vectors follow within moments."""
        self.dirty.add((entity, record_id))
        self.wake.set()

    def sync_one(self, entity, record_id):
        """Makes Qdrant match one record: new, changed, or gone."""
        name = COLLECTION[entity]
        with self.lock:
            with self.vault.tx() as db:
                text = live_text(db, entity, record_id)
                have = {r["point_id"]: (r["content_hash"], r["embed_model"]) for r in
                        db.execute("SELECT * FROM vector_points WHERE entity = ? AND entity_id = ?", (entity, record_id))}
            want = {}
            for n, piece in enumerate(chunks(text) if text else []):
                point = str(uuid.uuid5(uuid.NAMESPACE_OID, f"{entity}/{record_id}/{n}"))
                want[point] = (n, piece, hashlib.sha256(piece.encode()).hexdigest())
            if gone := [p for p in have if p not in want]:
                self._call("POST", f"/collections/{name}/points/delete?wait=true", points=gone)
            new = {p: w for p, w in want.items() if have.get(p) != (w[2], self.model_name)}
            if new:
                vectors = self.embed([w[1] for w in new.values()])
                self._call("PUT", f"/collections/{name}/points?wait=true", points=[
                    {"id": p, "vector": v, "payload": {"id": record_id, "chunk": w[0]}}
                    for (p, w), v in zip(new.items(), vectors)])
            with self.vault.tx() as db:
                db.execute("DELETE FROM vector_points WHERE entity = ? AND entity_id = ?", (entity, record_id))
                db.executemany("INSERT INTO vector_points VALUES (?,?,?,?,?,?,?)", [
                    (p, name, entity, record_id, n, self.model_name, digest) for p, (n, _, digest) in want.items()])
                if live_text(db, entity, record_id) != text:            # edited or forgotten in the meantime
                    self.dirty.add((entity, record_id))

    def check_all(self):
        """Finds every record whose vectors are missing, old or left over. Runs after unlock and once a day."""
        with self.vault.tx() as db:
            texts = {(e, r["id"]): r["text"] for e, query in LIVE_TEXT.items() for r in db.execute(query)}
            rows = db.execute("SELECT * FROM vector_points").fetchall()
        known = {}
        for r in rows:
            known.setdefault((r["entity"], r["entity_id"]), {})[r["point_id"]] = (r["chunk"], r["content_hash"], r["embed_model"])
        stored = {name: self._stored_ids(name) for name in COLLECTION.values()}
        wrong = set()
        for key, text in texts.items():
            want = {(n, hashlib.sha256(c.encode()).hexdigest(), self.model_name) for n, c in enumerate(chunks(text))}
            points = known.get(key, {})
            if set(points.values()) != want or not points.keys() <= stored[COLLECTION[key[0]]]:
                wrong.add(key)
        wrong |= known.keys() - texts.keys()
        with self.vault.tx() as db:                                     # so that sync_one stores them again
            db.executemany("DELETE FROM vector_points WHERE entity = ? AND entity_id = ?", [k for k in wrong if k in texts])
        listed = {r["point_id"] for r in rows}
        for name, ids in stored.items():
            if orphans := list(ids - listed):
                self._call("POST", f"/collections/{name}/points/delete?wait=true", points=orphans)
        self.dirty |= wrong
        self.checked_at = time.monotonic()
        return len(wrong)

    def work(self):
        """One round: create collections, check when due, then store everything that is waiting."""
        if not self.ready:
            self._collections()
        if not self.vault.unlocked:
            self.checked_at = None
            return
        if self.checked_at is None or time.monotonic() - self.checked_at > CHECK_EVERY:
            if found := self.check_all():
                log.info("index: %d records need new vectors", found)
        while self.dirty and not self.stopping:
            item = self.dirty.pop()
            try:
                self.sync_one(*item)
            except BaseException:
                self.dirty.add(item)
                raise

    def run(self):
        while not self.stopping:
            self.wake.clear()
            try:
                self.work()
                self.wake.wait(60)
            except Exception as e:                                      # Qdrant is down, or the vault was locked meanwhile
                self.ready, self.checked_at = False, None               # so everything is checked once it is back
                log.warning("index: waiting, %s", type(e).__name__)
                self.wake.clear()
                self.wake.wait(5)
