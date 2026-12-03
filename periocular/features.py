"""Hand-crafted periocular descriptors + a learned discriminative projection.

Descriptor  = spatial grid of multi-scale uniform-LBP histograms  +  HOG
Projection  = Hellinger (sqrt) normalisation -> PCA (whitened) -> LDA
The projection is learned on training identities only and applied to unseen users,
so a new person can be enrolled without retraining.
"""
import cv2
import numpy as np
from skimage.feature import local_binary_pattern
from sklearn.decomposition import PCA
from sklearn.discriminant_analysis import LinearDiscriminantAnalysis

from .detect import preprocess

LBP_SCALES = [(8, 1), (16, 2)]


def lbp_grid(gray, grid):
    feats = []
    gy, gx = grid
    h, w = gray.shape
    for P, R in LBP_SCALES:
        codes = local_binary_pattern(gray, P, R, method="uniform")
        nb = P + 2
        for i in range(gy):
            for j in range(gx):
                cell = codes[i * h // gy:(i + 1) * h // gy, j * w // gx:(j + 1) * w // gx]
                hist = np.bincount(cell.ravel().astype(np.int64), minlength=nb).astype(np.float32)
                feats.append(hist / (hist.sum() + 1e-6))
    return np.concatenate(feats)


def hog(gray):
    h, w = gray.shape
    d = cv2.HOGDescriptor((w, h), (16, 16), (8, 8), (8, 8), 9)
    v = d.compute(gray).ravel().astype(np.float32)
    return v / (np.linalg.norm(v) + 1e-6)


def describe(crop):
    """Raw descriptor of an aligned grayscale crop (periocular 192x80 or face 128x160)."""
    g = preprocess(crop)
    grid = (4, 8) if crop.shape[1] > crop.shape[0] else (8, 6)
    lbp = lbp_grid(g, grid)
    lbp /= np.linalg.norm(lbp) + 1e-6
    return np.concatenate([lbp, hog(g)])


def describe_many(crops):
    return np.stack([describe(c) for c in crops])


class DeepDescriptor:
    """Frozen self-supervised ViT (DINOv2-small, Apache-2.0) run through ONNX Runtime.

    Embedding = [CLS token, mean patch token, patch tokens average-pooled on a coarse spatial grid].
    The grid (2x6 for periocular, 3x3 for face) keeps WHERE features occur (left eye, right eye, brows),
    which plain mean pooling throws away. No GPU / PyTorch needed.
    """
    MEAN = np.array([0.485, 0.456, 0.406], np.float32)[:, None, None]
    STD = np.array([0.229, 0.224, 0.225], np.float32)[:, None, None]

    def __init__(self, path, threads=None):
        import onnxruntime as ort
        so = ort.SessionOptions()
        if threads:
            so.intra_op_num_threads = threads
        self.s = ort.InferenceSession(path, so, providers=["CPUExecutionProvider"])
        self.inp = self.s.get_inputs()[0].name

    def _prep(self, crop):
        size = (252, 112) if crop.shape[1] > crop.shape[0] else (154, 196)
        g = cv2.resize(preprocess(crop), size, interpolation=cv2.INTER_CUBIC).astype(np.float32) / 255.0
        return (np.repeat(g[None], 3, 0) - self.MEAN) / self.STD

    def __call__(self, crops, batch=16):
        crops = [crops] if isinstance(crops, np.ndarray) and crops.ndim == 2 else crops
        out = []
        for i in range(0, len(crops), batch):
            x = np.stack([self._prep(c) for c in crops[i:i + batch]])
            h = self.s.run(None, {self.inp: x})[0]
            gh, gw = x.shape[2] // 14, x.shape[3] // 14
            tok = h[:, 1:].reshape(len(x), gh, gw, -1)
            grid = (2, 6) if gw > gh else (3, 3)
            sp = [c.mean((1, 2)) for r in np.array_split(tok, grid[0], 1) for c in np.array_split(r, grid[1], 2)]
            out.append(np.concatenate([h[:, 0], h[:, 1:].mean(1)] + sp, 1))
        return np.concatenate(out)


class Projector:
    """(sqrt) -> PCA(whiten) -> LDA -> L2.  Output embeddings are compared by cosine similarity."""

    def __init__(self, n_pca=300, n_lda=16, sqrt=True):
        self.n_pca, self.n_lda, self.sqrt = n_pca, n_lda, sqrt

    def _pre(self, X):
        X = np.atleast_2d(X).astype(np.float32)
        return np.sqrt(np.abs(X)) if self.sqrt else X

    def fit(self, X, y):
        Xs = self._pre(X)
        self.mean_ = Xs.mean(0)
        self.pca = PCA(n_components=min(self.n_pca, len(X) - 1), whiten=True, random_state=0).fit(Xs - self.mean_)
        Z = self.pca.transform(Xs - self.mean_)
        n = self.n_lda or min(len(set(y)) - 1, Z.shape[1])
        self.lda = LinearDiscriminantAnalysis(n_components=n, solver="eigen", shrinkage="auto").fit(Z, y)
        return self

    def transform(self, X):
        Z = self.lda.transform(self.pca.transform(self._pre(X) - self.mean_))
        return Z / (np.linalg.norm(Z, axis=1, keepdims=True) + 1e-9)

    def save(self, path):
        """The whole projection is affine in the (sqrt-)descriptor: z = (x - mu) W + b.
        Store just mu, W, b as plain arrays (version-independent, < 1 MB)."""
        d = self.pca.n_components_
        b = self.lda.transform(np.zeros((1, d)))
        S = self.lda.transform(np.eye(d)) - b
        A = self.pca.components_.T / np.sqrt(self.pca.explained_variance_)[None]
        mu = self.mean_ + self.pca.mean_
        np.savez(path, mu=mu.astype(np.float32), W=(A @ S).astype(np.float32), b=b.ravel().astype(np.float32),
                 sqrt=np.array(self.sqrt))

    @staticmethod
    def load(path):
        return LinearProjector(path)


class LinearProjector:
    """Deployed form of Projector: identical output, no scikit-learn objects needed."""

    def __init__(self, path):
        z = np.load(path)
        self.mu, self.W, self.b, self.sqrt = z["mu"], z["W"], z["b"], bool(z["sqrt"])

    def transform(self, X):
        X = np.atleast_2d(X).astype(np.float32)
        X = np.sqrt(np.abs(X)) if self.sqrt else X
        Z = (X - self.mu) @ self.W + self.b
        return Z / (np.linalg.norm(Z, axis=1, keepdims=True) + 1e-9)
