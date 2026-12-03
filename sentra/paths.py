"""Where Sentra keeps things.

From source: everything stays in the repo (models/, db/, sentra_config.json), as before.
Installed (PyInstaller build): read-only files ship inside the bundle, and the user's data
(templates, audit log, settings) lives in %LOCALAPPDATA%\Sentra so it survives updates.
"""
import os
import sys

FROZEN = bool(getattr(sys, "frozen", False))
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BUNDLE = getattr(sys, "_MEIPASS", ROOT)

if FROZEN:
    DATA = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Sentra")
else:
    DATA = ROOT

MODELS = os.path.join(BUNDLE, "models")
DB = os.path.join(DATA, "db")
CONFIG = os.path.join(DATA, "sentra_config.json")
TEMPLATES = os.path.join(DB, "templates.json")
AUDIT = os.path.join(DB, "audit_log.jsonl")
ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")


def asset(name):
    return os.path.join(ASSETS, name)


def ensure_dirs():
    os.makedirs(DB, exist_ok=True)
