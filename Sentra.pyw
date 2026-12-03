"""Double-click launcher for Sentra from source (no console window)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sentra.app.run import main  # noqa: E402

sys.exit(main())
