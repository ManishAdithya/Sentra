"""Render sentra/assets/logo.svg into a multi-size Windows .ico (and a PNG for the website)."""
import io
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PIL import Image
from PySide6.QtCore import QBuffer, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = os.path.join(os.path.dirname(__file__), "..")
app = QGuiApplication(sys.argv[:1])
r = QSvgRenderer(os.path.join(ROOT, "sentra", "assets", "logo.svg"))
img = QImage(512, 512, QImage.Format.Format_ARGB32)
img.fill(Qt.GlobalColor.transparent)
p = QPainter(img)
p.setRenderHint(QPainter.RenderHint.Antialiasing)
r.render(p)
p.end()
buf = QBuffer()
buf.open(QBuffer.OpenModeFlag.WriteOnly)
img.save(buf, "PNG")
big = Image.open(io.BytesIO(bytes(buf.data())))
big.save(os.path.join(ROOT, "packaging", "sentra.ico"), sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
big.resize((180, 180), Image.LANCZOS).save(os.path.join(ROOT, "packaging", "icon-180.png"))
print("ok")
