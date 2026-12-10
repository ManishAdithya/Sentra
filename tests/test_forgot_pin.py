"""Forgot PIN: the PIN is never stored, so it can't be recovered. The owner proves who they are
with their Windows sign-in (the app's job, see sentra/winverify.py), then a new PIN and a fresh
eye enrolment replace the old template. No camera, no models, no Windows prompt."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_looks import GLASSES, OWNER, frames, make_auth  # noqa: E402


def test_reset_needs_the_windows_grant(tmp_path):
    auth = make_auth(tmp_path)
    with pytest.raises(PermissionError):
        auth.reset_pin("ana", "482915", frames(OWNER, seed=3))
    assert auth.verify("ana", "1234", frames(OWNER, seed=4))["accepted"]    # untouched


def test_reset_replaces_pin_template_and_looks(tmp_path):
    auth = make_auth(tmp_path)
    auth.add_look("ana", "1234", frames(OWNER, seed=1), frames(GLASSES, seed=2))
    assert auth.store.db["ana"].get("looks")
    auth.grant_reset("ana")
    v = auth.reset_pin("ana", "482915", frames(OWNER, seed=3))
    assert v == 2 and not auth.store.db["ana"].get("looks")
    assert auth.verify("ana", "482915", frames(OWNER, seed=4))["accepted"]
    assert auth.verify("ana", "1234", frames(OWNER, seed=4))["reason"] == "wrong PIN"


def test_grant_is_used_once_and_expires(tmp_path, monkeypatch):
    auth = make_auth(tmp_path)
    auth.grant_reset("ana")
    auth.reset_pin("ana", "482915", frames(OWNER, seed=3))
    with pytest.raises(PermissionError):
        auth.reset_pin("ana", "739164", frames(OWNER, seed=5))
    import periocular.system as system
    t = [1000.0]
    monkeypatch.setattr(system.time, "monotonic", lambda: t[0])
    auth.grant_reset("ana")
    t[0] += auth.RESET_GRANT_S + 1
    with pytest.raises(PermissionError):
        auth.reset_pin("ana", "739164", frames(OWNER, seed=5))


def test_failed_reset_keeps_the_old_profile(tmp_path, monkeypatch):
    auth = make_auth(tmp_path)
    auth.grant_reset("ana")
    monkeypatch.setattr(auth, "enrol", lambda *a: (_ for _ in ()).throw(RuntimeError("disk full")))
    with pytest.raises(RuntimeError):
        auth.reset_pin("ana", "482915", frames(OWNER, seed=3))
    assert auth.verify("ana", "1234", frames(OWNER, seed=4))["accepted"]
