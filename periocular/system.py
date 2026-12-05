"""Periocular authentication engine: embedding, enrolment, verification, revocation, audit log."""
import json
import os
import time

import numpy as np

from . import biohash as bh
from . import securefile
from .detect import periocular_crop
from .features import DeepDescriptor, Projector, describe

ROOT = os.path.join(os.path.dirname(__file__), "..")


class Embedder:
    """Aligned periocular crop -> fused, L2-normalised embedding (classical LBP/HOG + DINOv2)."""

    def __init__(self, model_dir=os.path.join(ROOT, "models")):
        cfg = json.load(open(os.path.join(model_dir, "config.json")))
        self.cfg = cfg
        self.mode = cfg["features"]
        self.proj = {k: Projector.load(os.path.join(model_dir, f"proj_{k}.npz")) for k in self.mode}
        if "deep" in self.mode:
            from .models import ensure
            self.deep = DeepDescriptor(ensure("dinov2_small.onnx"))
        else:
            self.deep = None

    def __call__(self, crops):
        crops = list(crops)
        parts = []
        if "classic" in self.mode:
            parts.append(self.proj["classic"].transform(np.stack([describe(c) for c in crops])))
        if "deep" in self.mode:
            parts.append(self.proj["deep"].transform(self.deep(crops)))
        z = np.hstack(parts)
        return z / np.linalg.norm(z, axis=1, keepdims=True)


class TemplateStore:
    """Store holding ONLY salts + BioHash bit-strings (no images, no raw embeddings), plus the
    failed-attempt counters used to throttle PIN guessing.

    On Windows the file is encrypted for the current user with DPAPI and every write is atomic
    (see securefile.py). An older plain-JSON store is read as before and migrated on load. A file
    that can't be read is moved aside (templates.json.corrupt-<time>), never overwritten, and the
    app starts with an empty store; `recovered_from` then names the file that was set aside."""

    MAX_FREE_FAILS = 5          # failed confirmations allowed before waiting is enforced
    BASE_WAIT_S, MAX_WAIT_S = 30, 900

    def __init__(self, path=os.path.join(ROOT, "db", "templates.json"), protect=None):
        self.path = path
        self.protect = securefile.IS_WINDOWS if protect is None else protect
        self.recovered_from = None
        os.makedirs(os.path.dirname(path), exist_ok=True)
        data, legacy = {}, False
        if os.path.exists(path):
            try:
                with open(path, "rb") as f:
                    data, legacy = securefile.decode(f.read())
            except securefile.StoreCorrupt as e:
                self.recovered_from = f"{path}.corrupt-{int(time.time())}"
                os.replace(path, self.recovered_from)
                data = {}
                self.log(event="store_corrupt", detail=str(e), moved_to=os.path.basename(self.recovered_from))
        if "users" in data:
            self.db, self.versions = data["users"], data.get("versions", {})
        else:
            self.db, self.versions = data, {u: r.get("version", 1) for u, r in data.items()}
        self.attempts = data.get("attempts", {}) if "users" in data else {}
        if legacy and self.db:
            self.save()                                       # migrate an old plain store
            self.log(event="store_migrated", protection="dpapi" if self.protect else "checksum")

    def save(self):
        obj = {"users": self.db, "versions": self.versions, "attempts": self.attempts}
        raw = securefile.encode(obj, use_dpapi=self.protect)
        securefile.atomic_write(self.path, raw, check=lambda back: securefile.decode(back))

    def log(self, **event):
        event["time"] = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(os.path.join(os.path.dirname(self.path), "audit_log.jsonl"), "a") as f:
            f.write(json.dumps(event) + "\n")

    # ---------- PIN / confirmation throttling ----------
    def wait_s(self, user, now=None):
        """Seconds before `user` may try again (0 = now). Waits double with each failure past
        MAX_FREE_FAILS, from 30 s up to 15 min. Uses the wall clock because it must survive a
        restart; a same-user attacker can reset it, which the threat model accepts."""
        a = self.attempts.get(user)
        if not a:
            return 0
        now = time.time() if now is None else now
        return max(0, int(a.get("until", 0) - now))

    def record_attempt(self, user, ok, now=None):
        now = time.time() if now is None else now
        if ok:
            if self.attempts.pop(user, None) is not None:
                self.save()
            return 0
        a = self.attempts.setdefault(user, {"fails": 0, "until": 0})
        a["fails"] += 1
        extra = a["fails"] - self.MAX_FREE_FAILS
        if extra >= 0:
            a["until"] = now + min(self.BASE_WAIT_S * 2 ** extra, self.MAX_WAIT_S)
        self.save()
        return self.wait_s(user, now)


class PeriocularAuth:
    def __init__(self, embedder=None, store=None):
        self.emb = embedder or Embedder()
        self.store = store or TemplateStore()
        self.threshold = self.emb.cfg["biohash_threshold"]

    def embed_frames(self, frames_gray, landmarks):
        crops = [periocular_crop(g, p) for g, p in zip(frames_gray, landmarks)]
        return self.emb(crops)

    def exists(self, user):
        return user in self.store.db

    def enrol(self, user, pin, embeddings):
        """Average several frames for a stable template, then BioHash it with a fresh salt.
        Refuses an existing username: a template can only be replaced after the owner has
        proved who they are by revoking it (which itself requires verification)."""
        if self.exists(user):
            self.store.log(event="enrol_refused", user=user, reason="username already enrolled")
            raise PermissionError(f"'{user}' is already enrolled; revoke it first (requires verification)")
        mean = embeddings.mean(0)
        mean /= np.linalg.norm(mean)
        salt = bh.new_salt()
        version = self.store.versions.get(user, 0) + 1
        self.store.versions[user] = version
        self.store.db[user] = {
            "salt": salt.hex(),
            "template": bh.to_hex(bh.biohash(mean, bh.derive_seed(pin, salt))),
            "bits": bh.N_BITS,
            "version": version,
            "enrolled": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        self.store.save()
        self.store.log(event="enrol", user=user, version=version, frames=len(embeddings))
        return version

    def verify(self, user, pin, embeddings, live=True):
        rec = self.store.db.get(user)
        if rec is None:
            return {"accepted": False, "reason": "unknown user", "score": 0.0}
        wait = self.store.wait_s(user)
        if wait > 0:
            self.store.log(event="verify_throttled", user=user, wait_s=wait)
            return {"accepted": False, "reason": "too many attempts", "score": None, "retry_in": wait}
        seed = bh.derive_seed(pin, bytes.fromhex(rec["salt"]))
        tmpl = bh.from_hex(rec["template"], rec["bits"])
        mean = embeddings.mean(0)
        mean /= np.linalg.norm(mean)
        probe = bh.biohash(mean, seed)[0]
        score = float(bh.similarity(probe, tmpl)[0, 0])
        accepted = bool(live and score >= self.threshold)
        reason = "ok" if accepted else ("liveness failed" if not live else "biometric mismatch")
        self.store.log(event="verify", user=user, score=round(score, 4), live=live,
                       accepted=accepted, threshold=self.threshold)
        self.store.record_attempt(user, accepted)
        return {"accepted": accepted, "reason": reason, "score": score, "threshold": self.threshold,
                "probe": bh.to_hex(probe), "template": rec["template"], "bits": rec["bits"]}

    def revoke(self, user, pin, embeddings, live=True):
        """Delete a (possibly compromised) template, but only after the owner passes a full
        verification (liveness + PIN + biometric). Re-enrol afterwards to reissue a new one."""
        res = self.verify(user, pin, embeddings, live=live)
        if not res["accepted"]:
            self.store.log(event="revoke_refused", user=user, reason=res["reason"])
            return {**res, "revoked": False}
        self.store.db.pop(user)
        self.store.save()
        self.store.log(event="revoke", user=user)
        return {**res, "revoked": True}
