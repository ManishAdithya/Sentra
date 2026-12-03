"""Cancelable biometric templates via BioHashing (Teoh et al., 2004).

template = sign( Q_k . e )   (1024 bits)    where e is the periocular embedding and Q_k is a random
orthonormal projection generated from a user-specific key k (PIN + random salt).

Properties shown in the evaluation:
  * Non-invertible-ish: only m sign bits are stored, never the embedding or the image.
  * Revocable: a new salt gives a new Q_k and a completely different template.
  * Unlinkable: templates of the same person under different keys look like impostors.
"""
import hashlib
import os

import numpy as np

N_BITS = 1024
PBKDF2_ITERS = 100_000


def derive_seed(pin: str, salt: bytes) -> int:
    """Stretch a short PIN + per-user salt into a 64-bit RNG seed (slow on purpose)."""
    dk = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, PBKDF2_ITERS, dklen=8)
    return int.from_bytes(dk, "big")


def new_salt() -> bytes:
    return os.urandom(16)


def projection(seed: int, dim: int, m: int = N_BITS) -> np.ndarray:
    """m x dim matrix built from independent random orthonormal blocks (m may exceed dim)."""
    rng = np.random.default_rng(seed)
    blocks = [np.linalg.qr(rng.standard_normal((dim, dim)))[0] for _ in range(-(-m // dim))]
    return np.hstack(blocks)[:, :m].T


def biohash(emb: np.ndarray, seed: int, m: int = N_BITS) -> np.ndarray:
    emb = np.atleast_2d(emb)
    return (emb @ projection(seed, emb.shape[1], m).T > 0).astype(np.uint8)


def similarity(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """1 - normalised Hamming distance (1 = identical codes, ~0.5 = unrelated)."""
    a, b = np.atleast_2d(a), np.atleast_2d(b)
    return 1.0 - (a[:, None, :] != b[None, :, :]).mean(-1)


def to_hex(bits: np.ndarray) -> str:
    return np.packbits(bits.ravel()).tobytes().hex()


def from_hex(h: str, m: int = N_BITS) -> np.ndarray:
    return np.unpackbits(np.frombuffer(bytes.fromhex(h), np.uint8))[:m]
