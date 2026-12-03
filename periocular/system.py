"""Periocular authentication engine: embedding, enrolment, verification, revocation, audit log."""
import json
import os
import time

import numpy as np

from . import biohash as bh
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
    """JSON store holding ONLY salts + BioHash bit-strings (no images, no raw embeddings)."""

    def __init__(self, path=os.path.join(ROOT, "db", "templates.json")):
        self.path = path
        os.makedirs(os.path.dirname(path), exist_ok=True)
        data = json.load(open(path)) if os.path.exists(path) else {}
        if "users" in data:
            self.db, self.versions = data["users"], data.get("versions", {})
        else:
            self.db, self.versions = data, {u: r.get("version", 1) for u, r in data.items()}

    def save(self):
        json.dump({"users": self.db, "versions": self.versions}, open(self.path, "w"), indent=2)

    def log(self, **event):
        event["time"] = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(os.path.join(os.path.dirname(self.path), "audit_log.jsonl"), "a") as f:
            f.write(json.dumps(event) + "\n")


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
