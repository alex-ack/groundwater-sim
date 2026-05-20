"""Degree-2 polynomial response surface in (recharge, pumping, K, Sy).

3^4 = 81-point full factorial design. Ridge-regularized normal equations,
per-pixel coefficients. Predictions are O(M*npix) with M=15 terms.
Valid only within the fitted parameter range.
"""
from dataclasses import dataclass
from typing import Callable, Dict, Optional, Tuple
import numpy as np

DEFAULT_RANGES = {
    "recharge_mm_yr": (50.0, 600.0),
    "pumping_m3_d":   (0.0, 2500.0),
    "K":              (3.0, 60.0),
    "Sy":             (0.08, 0.30),
}


def _features(recharge, pumping, K, Sy, ranges):
    def n(v, lo, hi):
        return (v - lo) / max(hi - lo, 1e-12)
    x1 = n(recharge, *ranges["recharge_mm_yr"])
    x2 = n(pumping,  *ranges["pumping_m3_d"])
    x3 = n(K,        *ranges["K"])
    x4 = n(Sy,       *ranges["Sy"])
    return np.array([
        1.0,
        x1, x2, x3, x4,
        x1*x1, x2*x2, x3*x3, x4*x4,
        x1*x2, x1*x3, x1*x4, x2*x3, x2*x4, x3*x4,
    ])


def _design(ranges):
    levels = {k: np.linspace(lo, hi, 3) for k, (lo, hi) in ranges.items()}
    pts = []
    for r in levels["recharge_mm_yr"]:
        for p in levels["pumping_m3_d"]:
            for k in levels["K"]:
                for s in levels["Sy"]:
                    pts.append({"recharge_mm_yr": float(r), "pumping_m3_d": float(p),
                                "K": float(k), "Sy": float(s)})
    return pts


@dataclass
class Surrogate:
    coefs: np.ndarray
    ranges: Dict[str, Tuple[float, float]]
    n_design: int
    in_sample_rmse: float

    def predict(self, recharge_mm_yr, pumping_m3_d, K, Sy):
        f = _features(recharge_mm_yr, pumping_m3_d, K, Sy, self.ranges)
        return np.tensordot(f, self.coefs, axes=([0], [0]))


def fit(run_one: Callable, ranges: Optional[Dict] = None,
        progress_cb: Optional[Callable] = None) -> Surrogate:
    ranges = ranges or DEFAULT_RANGES
    design = _design(ranges)
    N = len(design)
    F = np.array([_features(d["recharge_mm_yr"], d["pumping_m3_d"], d["K"], d["Sy"], ranges)
                  for d in design])
    M = F.shape[1]

    XtX = F.T @ F + 1e-3 * np.eye(M)
    A = np.linalg.solve(XtX, F.T)

    Ys = None
    for n, dp in enumerate(design):
        y = run_one(dp)
        if Ys is None:
            Ys = np.zeros((N,) + y.shape, dtype=np.float64)
        Ys[n] = y
        if progress_cb:
            progress_cb(n + 1, N)

    coefs = np.tensordot(A, Ys, axes=([1], [0]))
    preds = np.tensordot(F, coefs, axes=([1], [0]))
    rmse = float(np.sqrt(np.mean((preds - Ys) ** 2)))
    return Surrogate(coefs=coefs, ranges=ranges, n_design=N, in_sample_rmse=rmse)
