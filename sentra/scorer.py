"""Owner scoring: sliding window of periocular embeddings -> BioHash under the owner's key ->
similarity to the stored template. The PIN never stays in memory, only the derived projection.

Every embedding carries the (monotonic) time it was captured and the face track it came from.
A score is only ever computed from embeddings that are all
  * fresh: captured within max_age_s of now, and
  * from one track: the same tracked face,
so old evidence can't confirm the owner after they look away, and two people's eyes are never
averaged together."""
from collections import deque

import numpy as np

from periocular import biohash as bh


class OwnerScorer:
    def __init__(self, template_hex, bits, seed, dim, window=6, min_window=3, max_age_s=3.0, looks=()):
        self.template = bh.from_hex(template_hex, bits)
        # further enrolled looks (e.g. with glasses) under the same key; the best match counts
        self.templates = np.stack([self.template] + [bh.from_hex(h, bits) for h in looks])
        self.P = bh.projection(seed, dim, bits)          # (bits, dim), computed once
        self.buf = deque(maxlen=window)                  # (t, track, embedding)
        self.min_window = min_window
        self.max_age_s = max_age_s
        self.track = None

    @classmethod
    def from_store(cls, store, user, pin, dim, **kw):
        rec = store.db[user]
        seed = bh.derive_seed(pin, bytes.fromhex(rec["salt"]))
        return cls(rec["template"], rec["bits"], seed, dim, looks=rec.get("looks", ()), **kw)

    def clone(self):
        """A fresh scorer with the same template and projection (for restarting the engine
        without asking for the PIN again). The evidence window is not copied."""
        c = OwnerScorer.__new__(OwnerScorer)
        c.template, c.templates, c.P = self.template, self.templates, self.P
        c.buf = deque(maxlen=self.buf.maxlen)
        c.min_window, c.max_age_s, c.track = self.min_window, self.max_age_s, None
        return c

    def reset(self):
        """Forget the window, e.g. when the face disappears, so a new person never inherits
        the owner's embeddings."""
        self.buf.clear()
        self.track = None

    def add(self, emb, t=None, track=None):
        """Add one embedding captured at time t from face track `track`. An embedding from a
        different track than the ones in the window clears the window first."""
        if track is not None and self.track is not None and track != self.track:
            self.buf.clear()
        self.track = track if track is not None else self.track
        self.buf.append((t, track, np.asarray(emb, dtype=np.float64).ravel()))

    def expire(self, now):
        """Drop embeddings older than max_age_s."""
        if now is None:
            return
        while self.buf and self.buf[0][0] is not None and now - self.buf[0][0] > self.max_age_s:
            self.buf.popleft()

    def fresh_count(self, now=None):
        self.expire(now)
        return len(self.buf)

    def newest(self):
        return self.buf[-1][0] if self.buf else None

    def mean(self, now=None):
        """Unit-length mean of the fresh window (raw embedding space), or None if too few."""
        self.expire(now)
        if len(self.buf) < self.min_window:
            return None
        m = np.mean([e for _, _, e in self.buf], axis=0)
        return m / (np.linalg.norm(m) + 1e-12)

    def score(self, now=None):
        """Similarity of the averaged fresh window to the template, or None if there are fewer
        than min_window fresh embeddings."""
        self.expire(now)
        if len(self.buf) < self.min_window:
            return None
        m = np.mean([e for _, _, e in self.buf], axis=0)
        m /= np.linalg.norm(m) + 1e-12
        probe = (self.P @ m > 0).astype(np.uint8)
        return float((probe == self.templates).mean(1).max())
