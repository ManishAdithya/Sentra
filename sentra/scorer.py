"""Owner scoring: sliding window of periocular embeddings -> BioHash under the owner's key ->
similarity to the stored template. The PIN never stays in memory, only the derived projection."""
from collections import deque

import numpy as np

from periocular import biohash as bh


class OwnerScorer:
    def __init__(self, template_hex, bits, seed, dim, window=6, min_window=3):
        self.template = bh.from_hex(template_hex, bits)
        self.P = bh.projection(seed, dim, bits)          # (bits, dim), computed once
        self.buf = deque(maxlen=window)
        self.min_window = min_window

    @classmethod
    def from_store(cls, store, user, pin, dim, **kw):
        rec = store.db[user]
        seed = bh.derive_seed(pin, bytes.fromhex(rec["salt"]))
        return cls(rec["template"], rec["bits"], seed, dim, **kw)

    def reset(self):
        """Forget the window, e.g. when the face disappears, so a new person never inherits
        the owner's embeddings."""
        self.buf.clear()

    def add(self, emb):
        self.buf.append(np.asarray(emb, dtype=np.float64).ravel())

    def score(self):
        if len(self.buf) < self.min_window:
            return None
        m = np.mean(self.buf, axis=0)
        m /= np.linalg.norm(m) + 1e-12
        probe = (self.P @ m > 0).astype(np.uint8)
        return float((probe == self.template).mean())
