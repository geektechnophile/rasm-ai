"""Sync merge: the newest edit wins, separately for each field."""
import time

MAX_SKEW_MS = 5 * 60 * 1000


class HybridClock:
    """Stamps sort correctly as plain text and stay ordered even if the wall clock steps back."""
    def __init__(self, device_id, now_ms=lambda: int(time.time() * 1000)):
        self.device_id, self.now_ms, self.ms, self.n = device_id, now_ms, 0, 0

    def tick(self):                              # call for every local edit
        now = self.now_ms()
        self.ms, self.n = (now, 0) if now > self.ms else (self.ms, self.n + 1)
        return f"{self.ms:013d}-{self.n:04x}-{self.device_id}"

    def observe(self, stamp):                    # call for every received edit
        ms, n = int(stamp[:13]), int(stamp[14:18], 16)
        if ms > self.now_ms() + MAX_SKEW_MS:
            raise ValueError("E_CLOCK_SKEW")
        if ms > self.ms:    self.ms, self.n = ms, n
        elif ms == self.ms: self.n = max(self.n, n)


def apply_op(rows, clocks, op):
    """Safe to repeat and safe in any order. A delete is an edit that sets deleted_at."""
    for field, value in op["fields"].items():
        k = (op["entity"], op["entity_id"], field)
        if op["hlc"] > clocks.get(k, ""):
            clocks[k] = op["hlc"]
            rows.setdefault(k[:2], {})[field] = value
