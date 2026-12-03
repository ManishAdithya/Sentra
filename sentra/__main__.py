"""Sentra: identity-aware screen guard.

    python -m sentra             open the desktop app
    python -m sentra --dry-run   open it in test mode (logs locks instead of locking)
"""
import sys

from .app.run import main

if __name__ == "__main__":
    sys.exit(main())
