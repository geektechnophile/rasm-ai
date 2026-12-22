"""Small helpers used by several services."""
import math, os, re, time, uuid
from datetime import datetime, timezone


def uuid7():
    """Ids that sort by creation time."""
    b = bytearray(int(time.time() * 1000).to_bytes(6, "big") + os.urandom(10))
    b[6], b[8] = 0x70 | b[6] & 0x0F, 0x80 | b[8] & 0x3F
    return str(uuid.UUID(bytes=bytes(b)))


def now():
    """UTC as sortable text, for example 2026-12-22T06:30:00.123Z."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


PIECE = re.compile(r"[A-Za-z]+|\d|[^\sA-Za-z\d]")


def tokens(text):
    """Estimate without a tokenizer. Compared with Qwen's own: from 3% low to 50% high for normal text and code."""
    count = text.count("\n") / 2
    for piece in PIECE.findall(text):             # a word, one digit or one sign
        count += 1 + max(0, len(piece) - 7) / 5 if piece.isascii() else len(piece.encode()) / 1.9
    return math.ceil(count * 1.1)


def clip(text, limit):
    """Cuts at a space so that the text has at most `limit` tokens."""
    if tokens(text) <= limit:
        return text
    while text and (size := tokens(text) + 2) > limit:
        text = text[:min(len(text) - 1, int(len(text) * limit / size))]
    return text.rsplit(" ", 1)[0] + " …"
