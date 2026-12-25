from collections import deque
import threading
import time


class DataQueue(object):
    """Bounded cache queue. push() appends to ring cache (never blocks on consumers);
    read_row(row_num) is non-destructive and reads from the newest row (1-based)."""

    def __init__(self, spec):
        self.id = spec["id"]
        self.name = spec["name"]
        self.columns = spec.get("columns", [])
        self.col_names = [c["name"] for c in self.columns]
        self.cache_rows = int(spec.get("cacheRows", 256))
        self.async_trigger = bool(spec.get("asyncTrigger", False))
        self.trigger_flow_ids = list(spec.get("triggerFlowIds", []))
        self._rows = deque(maxlen=self.cache_rows)
        self._seq = 0
        self._lock = threading.RLock()
        self._callbacks = []

    def add_callback(self, fn):
        self._callbacks.append(fn)

    def push(self, row_dict):
        with self._lock:
            self._seq += 1
            seq = self._seq
            record = {"seq": seq, "timestamp": time.time(), "row": dict(row_dict)}
            self._rows.append(record)
        for cb in list(self._callbacks):
            cb(self, record)
        return seq

    def read_row(self, row_num=1):
        row_num = max(1, int(row_num))
        with self._lock:
            if len(self._rows) < row_num:
                return None
            return self._rows[-row_num]

    def __len__(self):
        with self._lock:
            return len(self._rows)

    def snapshot(self, limit=50):
        with self._lock:
            items = list(self._rows)[-limit:][::-1]
            return [{"seq": r["seq"], "timestamp": r["timestamp"], "row": dict(r["row"])} for r in items]
