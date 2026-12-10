"""Periocular authentication engine: embedding, enrolment, verification, revocation, audit log."""
import hashlib
import json
import os
import time

import numpy as np

from . import biohash as bh
from . import securefile
from .detect import periocular_crop
from .features import DeepDescriptor, Projector, describe

ROOT = os.path.join(os.path.dirname(__file__), "..")
MAX_LOOKS = 2                       # extra enrolled looks per user (e.g. with / without glasses)
LOOK_MIN_SIMILARITY = 0.55          # a new look must still resemble an enrolled one (unrelated people ~0.5)


def templates(rec):
    """Every BioHash template of a user record: the first enrolment, then any added looks."""
    return [rec["template"]] + list(rec.get("looks", []))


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


PIN_TAG_BITS = 12


def pin_tag(pin, salt):
    """A 12-bit tag of the PIN (3 hex digits), as slow to compute as the template key."""
    dk = hashlib.pbkdf2_hmac("sha256", pin.encode(), b"sentra-pin-tag|" + salt, bh.PBKDF2_ITERS, dklen=2)
    return f"{int.from_bytes(dk, 'big') >> (16 - PIN_TAG_BITS):03x}"


class PeriocularAuth:
    def __init__(self, embedder=None, store=None):
        self.emb = embedder or Embedder()
        self.store = store or TemplateStore()
        self.threshold = self.emb.cfg["biohash_threshold"]
        self._reset_grants = {}               # user -> monotonic time the owner proved it another way

    def embed_frames(self, frames_gray, landmarks):
        crops = [periocular_crop(g, p) for g, p in zip(frames_gray, landmarks)]
        return self.emb(crops)

    def exists(self, user):
        return user in self.store.db

    def check_pin(self, user, pin):
        """Catch a mistyped PIN straight away, before the camera step. Each profile keeps a short
        PIN tag (PIN_TAG_BITS bits), not a full PIN hash: a wrong PIN is caught 4095 times in
        4096, but someone who steals and decrypts the profile file still can't confirm a PIN
        offline. It only narrows the guesses, and the PIN alone opens nothing without the eyes.
        A wrong PIN counts as a failed attempt for the throttle."""
        rec = self.store.db.get(user)
        if rec is None:
            return {"ok": False, "reason": "unknown user"}
        wait = self.store.wait_s(user)
        if wait > 0:
            return {"ok": False, "reason": "too many attempts", "retry_in": wait}
        if "pin_tag" not in rec:                              # made before PIN tags: can't tell yet
            return {"ok": True, "reason": "unchecked"}
        if pin_tag(pin, bytes.fromhex(rec["salt"])) == rec["pin_tag"]:
            return {"ok": True, "reason": "ok"}
        self.store.log(event="wrong_pin", user=user)
        wait = self.store.record_attempt(user, False)
        return {"ok": False, "reason": "wrong PIN", "retry_in": wait}

    RESET_GRANT_S = 300.0

    def grant_reset(self, user):
        """The app proved the owner is at the keyboard another way (their Windows sign-in, see
        sentra/winverify.py). Allows one PIN reset for `user` within RESET_GRANT_S. Kept in memory
        only: a restart forgets it."""
        self._reset_grants[user] = time.monotonic()
        self.store.log(event="pin_reset_authorised", user=user, by="windows sign-in")

    def reset_pin(self, user, pin, embeddings):
        """Forgot PIN: replace the template with a new one under a new PIN. The old template can't
        be reused (it is locked with the old PIN, which is never stored), so the eyes are enrolled
        again and every extra look goes with it. Needs a grant_reset() for this user, used once."""
        granted = self._reset_grants.pop(user, None)
        if granted is None or time.monotonic() - granted > self.RESET_GRANT_S:
            self.store.log(event="pin_reset_refused", user=user, reason="not authorised")
            raise PermissionError("Confirm it's you with your Windows sign-in first.")
        if not self.exists(user):
            raise PermissionError(f"'{user}' is not enrolled")
        old = self.store.db.pop(user)
        try:
            version = self.enrol(user, pin, embeddings)
        except Exception:
            self.store.db[user] = old                 # never leave the owner without a profile
            raise
        self.store.record_attempt(user, True)         # a fresh start for the throttle
        self.store.log(event="pin_reset", user=user, version=version)
        return version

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
            "pin_tag": pin_tag(pin, salt),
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
        if "pin_tag" in rec and pin_tag(pin, bytes.fromhex(rec["salt"])) != rec["pin_tag"]:
            self.store.log(event="verify", user=user, reason="wrong PIN", accepted=False)
            self.store.record_attempt(user, False)
            return {"accepted": False, "reason": "wrong PIN", "score": None}
        seed = bh.derive_seed(pin, bytes.fromhex(rec["salt"]))
        mean = embeddings.mean(0)
        mean /= np.linalg.norm(mean)
        probe = bh.biohash(mean, seed)[0]
        # the best match over every enrolled look (the first enrolment, plus e.g. "with glasses")
        score = max(float(bh.similarity(probe, bh.from_hex(h, rec["bits"]))[0, 0]) for h in templates(rec))
        accepted = bool(live and score >= self.threshold)
        reason = "ok" if accepted else ("liveness failed" if not live else "biometric mismatch")
        self.store.log(event="verify", user=user, score=round(score, 4), live=live,
                       accepted=accepted, threshold=self.threshold)
        if accepted and "pin_tag" not in rec:                # older profile: the PIN is proven now
            rec["pin_tag"] = pin_tag(pin, bytes.fromhex(rec["salt"]))
            self.store.save()
        self.store.record_attempt(user, accepted)
        return {"accepted": accepted, "reason": reason, "score": score, "threshold": self.threshold,
                "probe": bh.to_hex(probe), "template": rec["template"], "bits": rec["bits"]}

    def add_look(self, user, pin, verify_embeddings, new_embeddings, live=True):
        """Add a second look (e.g. with glasses) to an enrolled user. Only after the owner passes a
        full verification (liveness + PIN + biometric) as they are enrolled now; the caller must make
        sure the new frames come from the same person, straight after that verification. The new
        template uses the same key, so it is as revocable as the first: revoking removes all looks."""
        res = self.verify(user, pin, verify_embeddings, live=live)
        if not res["accepted"]:
            self.store.log(event="add_look_refused", user=user, reason=res["reason"])
            return {**res, "added": False}
        rec = self.store.db[user]
        looks = rec.setdefault("looks", [])
        if len(looks) >= MAX_LOOKS:
            self.store.log(event="add_look_refused", user=user, reason="too many looks")
            return {**res, "added": False, "reason": f"already {MAX_LOOKS} extra looks; revoke and re-enrol to reset"}
        seed = bh.derive_seed(pin, bytes.fromhex(rec["salt"]))
        mean = new_embeddings.mean(0)
        mean /= np.linalg.norm(mean)
        new = bh.biohash(mean, seed)[0]
        # glasses change the eye region, but it is still the same person: well above the ~0.5 of two
        # unrelated people (an owner with glasses scored ~0.6 in the volunteer pilot)
        sim = max(float(bh.similarity(new, bh.from_hex(h, rec["bits"]))[0, 0]) for h in templates(rec))
        if sim < LOOK_MIN_SIMILARITY:
            self.store.log(event="add_look_refused", user=user, reason="new look unlike the owner",
                           score=round(sim, 4))
            return {**res, "added": False, "new_look_score": sim,
                    "reason": "The new look doesn't resemble your enrolled one enough. Stay in view and try again."}
        looks.append(bh.to_hex(new))
        self.store.save()
        self.store.log(event="add_look", user=user, looks=len(looks), frames=len(new_embeddings),
                       score=round(sim, 4))
        return {**res, "added": True, "looks": len(looks), "new_look_score": sim}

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
