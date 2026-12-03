"""Downloads the two free pretrained models on first use (about 92 MB in total)."""
import os
import urllib.request

MODEL_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "models"))
URLS = {
    "face_landmarker.task": "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
    "dinov2_small.onnx": "https://huggingface.co/onnx-community/dinov2-small-ONNX/resolve/main/onnx/model.onnx",
}


def ensure(name):
    path = os.path.join(MODEL_DIR, name)
    if not os.path.exists(path):
        os.makedirs(MODEL_DIR, exist_ok=True)
        print(f"Downloading {name} (one time only) ...")
        tmp = path + ".part"
        urllib.request.urlretrieve(URLS[name], tmp)
        os.replace(tmp, path)
    return path


if __name__ == "__main__":
    for n in URLS:
        print(ensure(n))
