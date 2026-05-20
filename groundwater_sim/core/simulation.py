"""2D Boussinesq groundwater flow.

    Sy dh/dt = d/dx(K h dh/dx) + d/dy(K h dh/dy) + R - Q

Explicit FD, arithmetic-mean transmissivity at faces. CFL bound:
    dt <= Sy dx^2 / (4 K_max h_max)
"""
from dataclasses import dataclass, field
from typing import List, Optional, Tuple, Union
import numpy as np
import time


@dataclass
class Well:
    col: int
    row: int
    rate_m3_d: float        # negative = pumping
    name: str = ""


@dataclass
class SimParams:
    nx: int
    ny: int
    dx: float                                       # m

    h_initial: np.ndarray                           # (ny, nx) m

    K: Union[float, np.ndarray] = 15.0              # m/d
    Sy: float = 0.15
    recharge_mm_yr: Union[float, np.ndarray] = 200.0

    wells: List[Well] = field(default_factory=list)

    days: float = 365.0
    snapshot_count: int = 30

    fixed_head_mask: Optional[np.ndarray] = None    # default: top + bottom rows


@dataclass
class SimResult:
    head: np.ndarray
    snapshots: List[Tuple[float, np.ndarray]]
    dt: float
    elapsed_s: float
    n_steps: int


def _as_array(value, shape):
    if isinstance(value, np.ndarray):
        if value.shape != shape:
            raise ValueError(f"expected {shape}, got {value.shape}")
        return value.astype(np.float64)
    return np.full(shape, float(value), dtype=np.float64)


def simulate(p: SimParams) -> SimResult:
    t0 = time.time()
    ny, nx = p.ny, p.nx
    if p.h_initial.shape != (ny, nx):
        raise ValueError(f"h_initial must be {(ny, nx)}, got {p.h_initial.shape}")

    h = p.h_initial.astype(np.float64).copy()
    K = _as_array(p.K, (ny, nx))
    R_md = (_as_array(p.recharge_mm_yr, (ny, nx)) / 1000.0) / 365.0

    if p.fixed_head_mask is None:
        fixed = np.zeros_like(h, dtype=bool)
        fixed[0, :] = True
        fixed[-1, :] = True
    else:
        if p.fixed_head_mask.shape != (ny, nx):
            raise ValueError("fixed_head_mask shape mismatch")
        fixed = p.fixed_head_mask.astype(bool)
    h_fixed = h.copy()

    cell_area = p.dx * p.dx
    h_max = max(float(h.max()), 1.0)
    K_max = float(K.max())
    dt = min(1.0, 0.20 * p.Sy * p.dx ** 2 / (4.0 * K_max * h_max))
    if dt <= 0 or not np.isfinite(dt):
        raise RuntimeError(f"invalid dt={dt}")

    snap_interval = max(p.days / max(p.snapshot_count, 1), dt)
    snapshots: List[Tuple[float, np.ndarray]] = []

    t = 0.0
    next_snap = 0.0
    n_steps = 0

    while t < p.days and n_steps < 1_000_000:
        T = K * h
        TE = 0.5 * (T[:, :-1] + T[:, 1:])
        TN = 0.5 * (T[:-1, :] + T[1:, :])

        qx = TE * (h[:, 1:] - h[:, :-1]) / p.dx
        qy = TN * (h[1:, :] - h[:-1, :]) / p.dx

        div = np.zeros_like(h)
        div[:, 1:-1] += (qx[:, 1:] - qx[:, :-1]) / p.dx
        div[1:-1, :] += (qy[1:, :] - qy[:-1, :]) / p.dx

        h_new = h + (dt / p.Sy) * (div + R_md)

        for w in p.wells:
            if 0 <= w.row < ny and 0 <= w.col < nx:
                h_new[w.row, w.col] += (w.rate_m3_d / cell_area) * dt / p.Sy

        h_new[fixed] = h_fixed[fixed]
        np.maximum(h_new, 0.0, out=h_new)

        h = h_new
        t += dt
        n_steps += 1

        if t >= next_snap:
            snapshots.append((t, h.copy()))
            next_snap += snap_interval

    return SimResult(head=h, snapshots=snapshots, dt=dt,
                     elapsed_s=time.time() - t0, n_steps=n_steps)
