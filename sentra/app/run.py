"""Start the Sentra desktop app (single instance)."""
import argparse
import os
import sys


def main(argv=None):
    ap = argparse.ArgumentParser(prog="sentra")
    ap.add_argument("--dry-run", action="store_true", default=None, help="test mode: log locks instead of locking")
    ap.add_argument("--startup", action="store_true", help="launched at sign-in: ask to confirm and start guarding")
    ap.add_argument("--selftest", metavar="FILE", help=argparse.SUPPRESS)
    args, _ = ap.parse_known_args(argv)
    if args.selftest:
        return selftest(args.selftest)

    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Sentra.ScreenGuard")

    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv[:1])
    app.setApplicationName("Sentra")
    app.setQuitOnLastWindowClosed(False)

    # second launch -> bring the running window forward instead
    sock = QLocalSocket()
    sock.connectToServer("sentra-single-instance")
    if sock.waitForConnected(300):
        sock.write(b"show")
        sock.flush()
        sock.waitForBytesWritten(300)
        return 0

    from .theme import body_font, stylesheet
    from .window import MainWindow
    app.setFont(body_font(14))
    app.setStyleSheet(stylesheet())
    win = MainWindow(dry_run=args.dry_run, startup=args.startup)

    QLocalServer.removeServer("sentra-single-instance")
    server = QLocalServer()
    server.listen("sentra-single-instance")
    server.newConnection.connect(lambda: (server.nextPendingConnection(), win.bring_to_front()))

    win.show()
    return app.exec()


def selftest(out_path):
    """Load everything a normal start loads (models, landmarker, engine, UI modules) without
    opening a window or the camera, and write "ok" or the traceback to out_path.
    Used to check a packaged build: Sentra.exe --selftest result.txt"""
    import traceback
    try:
        from .. import paths
        import periocular.models as pm
        pm.MODEL_DIR = paths.MODELS
        from periocular.system import Embedder, PeriocularAuth, TemplateStore
        PeriocularAuth(embedder=Embedder(model_dir=paths.MODELS), store=TemplateStore(paths.TEMPLATES))
        from periocular.detect import Landmarker
        Landmarker(video=True, num_faces=3, head_pose=True)
        from periocular.session import Session  # noqa: F401
        from ..engine import Engine  # noqa: F401
        from . import motion, pages, window  # noqa: F401
        result, code = "ok\n", 0
    except Exception:
        result, code = traceback.format_exc(), 1
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(result)
    return code


if __name__ == "__main__":
    sys.exit(main())
