# PyInstaller spec for the Sentra desktop app (Windows, one-folder build).
#
#   .venv\Scripts\pyinstaller packaging\sentra.spec --noconfirm
#
# Output: dist\Sentra\Sentra.exe (zip the dist\Sentra folder to distribute).
import os

from PyInstaller.utils.hooks import collect_all, collect_dynamic_libs

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

mp_datas, mp_bins, mp_hidden = collect_all("mediapipe")
datas = [
    (os.path.join(ROOT, "models", "config.json"), "models"),
    (os.path.join(ROOT, "models", "proj_classic.npz"), "models"),
    (os.path.join(ROOT, "models", "proj_deep.npz"), "models"),
    (os.path.join(ROOT, "models", "dinov2_small.onnx"), "models"),
    (os.path.join(ROOT, "models", "face_landmarker.task"), "models"),
    (os.path.join(ROOT, "sentra", "assets"), os.path.join("sentra", "assets")),
] + mp_datas
binaries = mp_bins + collect_dynamic_libs("onnxruntime")

a = Analysis(
    [os.path.join(ROOT, "Sentra.pyw")],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=mp_hidden + ["sentra.app.run", "sentra.winverify", "winrt.windows.security.credentials.ui", "winrt.windows.foundation", "sklearn.decomposition", "sklearn.discriminant_analysis"],
    excludes=["tkinter", "fastapi", "uvicorn", "pytest", "IPython", "pystray",
              "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore", "PySide6.QtQuick",
              "PySide6.QtQml", "PySide6.QtMultimedia", "PySide6.QtCharts", "PySide6.QtDataVisualization"],
    noarchive=False,
)
# (matplotlib stays: mediapipe imports it at load time.)
# Drop large pieces Sentra never loads: video-file decoding, software OpenGL, Qt Quick/QML/PDF,
# and Qt's UI translations.
DROP = ("opencv_videoio_ffmpeg", "opengl32sw.dll", "Qt6Quick", "Qt6Qml", "Qt6Pdf", "Qt6VirtualKeyboard",
        os.path.join("PySide6", "translations"))
a.binaries = [b for b in a.binaries if not any(d in b[0] for d in DROP)]
a.datas = [d for d in a.datas if not any(x in d[0] for x in DROP)]

pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Sentra",
    icon=os.path.join(ROOT, "packaging", "sentra.ico"),
    console=False,
    disable_windowed_traceback=False,
    version=None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Sentra", strip=False, upx=False)
