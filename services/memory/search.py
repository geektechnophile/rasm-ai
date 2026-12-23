"""Hybrid search: by meaning (Qdrant) and by words (SQLite), joined into one ranked list."""
import re
from datetime import datetime, timezone

import httpx

from common.util import clip, tokens
from memory.index import QUERY_PREFIX, chunks
from memory.store import live_text

STOP = frozenset("""a about again all also am an and any are as at back be been but by can could did do does for from get go got
good had has have he hello help her hey hi him his how i if in into is it its just know let like make me more my need night no
not now of off ok okay on one or our out over please say see she should so some tell thank thanks than that the their them then
there these they thing think this to too up us very want was we were what when where which who why will with would yes yet you
your""".split())
DETAILS = {        # when it was said, what it is, and which half of life it belongs to
    "thought_seeds": "SELECT captured_at AS at, 'idea' AS kind, domain FROM thought_seeds WHERE id = ?",
    "principles": """SELECT v.valid_from AS at, p.kind, p.domain FROM principles p
                     JOIN principle_versions v ON v.principle_id = p.id AND v.version = p.current_version WHERE p.id = ?""",
    "messages": "SELECT created_at AS at, CASE role WHEN 'user' THEN 'you' ELSE 'jarvis' END AS kind, NULL AS domain FROM messages WHERE id = ?",
}
MEMORY = ("thought_seeds", "messages")


def content_words(text):
    """The words worth searching for. Empty for small talk such as "ok, thanks"."""
    return [w for w in dict.fromkeys(re.findall(r"\w+", text.lower())) if len(w) > 1 and w not in STOP][:32]


class Search:
    def __init__(self, vault, index, embed, settings):
        self.vault, self.index, self.embed, self.set = vault, index, embed, settings

    def find(self, text, entities=(*MEMORY, "principles"), limit=8, max_tokens=None, domain=None, skip=(), vector=None):
        """Returns (items, complete). complete is False when Qdrant is down and only words were searched."""
        words, s = content_words(text), self.set
        if not words:
            return [], True
        by_meaning, complete = [], True
        try:
            vector = vector or self.embed([QUERY_PREFIX + text])[0]
            for entity in entities:
                by_meaning += [(score, entity, record_id, chunk) for record_id, chunk, score in
                               self.index.search(vector, entity, s["candidates"], s["min_similarity"])]
        except httpx.HTTPError:
            by_meaning, complete = [], False
        found = {}                                              # (entity, id): [score, best piece]
        with self.vault.tx() as db:
            for _, entity, record_id, chunk in sorted(by_meaning, reverse=True)[:s["candidates"]]:
                key = (entity, record_id)
                if key in found or not (full := live_text(db, entity, record_id)):
                    continue                                    # another piece of the same note, or already forgotten
                pieces = chunks(full)
                found[key] = [1 / (s["rank_k"] + len(found)), pieces[min(chunk, len(pieces) - 1)]]
            query = " OR ".join(f'"{w}"' for w in words)
            for rank, r in enumerate(db.execute(
                    f"""SELECT entity, entity_id, snippet(search_fts, 2, '', '', ' … ', 60) AS piece FROM search_fts
                        WHERE search_fts MATCH ? AND entity IN ({','.join('?' * len(entities))}) ORDER BY rank LIMIT ?""",
                    (query, *entities, s["candidates"]))):
                entry = found.setdefault((r["entity"], r["entity_id"]), [0, r["piece"]])
                entry[0] += s["weight_words"] / (s["rank_k"] + rank)
            items = []
            for (entity, record_id), (score, piece) in found.items():
                d = db.execute(DETAILS[entity], (record_id,)).fetchone()
                if record_id in skip or piece.strip().lower() == text.strip().lower():
                    continue
                days = max(0, (datetime.now(timezone.utc) - datetime.fromisoformat(d["at"])).total_seconds() / 86400)
                score *= 1 + s["recent_boost"] * 0.5 ** (days / s["recent_half_life_days"])
                if domain and d["domain"] == domain:
                    score *= 1 + s["same_domain_boost"]
                if d["kind"] == "jarvis":
                    score *= s["weight_jarvis_said"]
                elif d["kind"] == "you" and piece.rstrip().endswith("?"):
                    score *= s["weight_you_asked"]
                items.append({"entity": entity, "id": record_id, "kind": d["kind"], "domain": d["domain"], "at": d["at"],
                              "text": piece, "score": round(score, 4)})
        items.sort(key=lambda i: -i["score"])
        kept, used = [], 0
        for i in items:
            size = tokens(i["text"]) + 12                       # 12 = its date and label in the prompt
            if len(kept) < limit and (max_tokens is None or used + size <= max_tokens):
                kept.append(i)
                used += size
        return kept, complete

    def recent(self, session_id, max_tokens):
        """The end of the conversation, oldest first. The newest message is shortened rather than dropped."""
        with self.vault.tx() as db:
            rows = db.execute("SELECT id, role, text FROM messages WHERE session_id = ? ORDER BY created_at DESC, id DESC LIMIT 40",
                              (session_id,)).fetchall()
        out = []
        for r in rows:
            size = tokens(r["text"]) + 5
            if size > max_tokens and out:
                break
            out.append({"id": r["id"], "role": r["role"], "text": clip(r["text"], max_tokens)})
            max_tokens -= size
            if max_tokens <= 0:
                break
        return out[::-1]
