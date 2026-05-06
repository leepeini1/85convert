from __future__ import annotations

from dataclasses import dataclass
from math import exp, hypot, isclose, sqrt
from statistics import mean
from typing import Sequence

PIVOT_EPSILON = 1e-15
IDW_NEAR_ZERO = 1e-12
HULL_BOUNDARY_TOLERANCE = 1e-9
GEOMETRY_ASPECT_LIMIT = 5.0
RELIABILITY_RATIO_MID = 0.5
RELIABILITY_RATIO_LOW = 1.5
FIT_RMSE_CRITICAL = 0.05
FIT_MAX_ABS_CRITICAL = 0.10
RESIDUAL_RANGE_CRITICAL = 0.20
LOO_RMSE_CRITICAL = 0.10
LOO_MEAN_IMPROVEMENT_RATIO = 1.2
LOW_RELIABILITY_RATIO = 0.30


@dataclass(frozen=True)
class PointRecord:
    id: str
    x: float
    y: float
    h: float
    h85: float | None = None
    n_egm: float | None = None


@dataclass(frozen=True)
class Plane:
    a: float
    b: float
    c: float

    def predict(self, x: float, y: float) -> float:
        return self.a * x + self.b * y + self.c


@dataclass(frozen=True)
class ConversionConfig:
    points: str
    controls: str
    out_dir: str
    egm: str | None = None
    pgm: str | None = None
    coord_type: str = "xy"
    from_crs: str | None = None
    central_meridian: float | None = None
    false_easting: float = 500000.0
    false_northing: float = 0.0
    decay_distance: float | None = None
    clamp_margin: float = 0.03


@dataclass(frozen=True)
class HeightModel:
    plane: Plane
    residual_mean: float
    residual_min: float
    residual_max: float
    center_x: float
    center_y: float
    hull: list[tuple[float, float]]
    decay_distance: float
    clamp_margin: float | None
    diagnostics: dict
    control_results: list[dict]
    loo_results: list[dict]


def residual_of(point: PointRecord) -> float:
    if point.h85 is None:
        raise ValueError(f"控制点 {point.id} 缺少 H85")
    if point.n_egm is None:
        raise ValueError(f"点 {point.id} 缺少 EGM 模型值 N")
    return point.h85 - (point.h - point.n_egm)


def solve_linear_system(matrix: list[list[float]], vector: list[float]) -> list[float]:
    n = len(vector)
    aug = [row[:] + [vector[i]] for i, row in enumerate(matrix)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(aug[r][col]))
        if abs(aug[pivot][col]) < PIVOT_EPSILON:
            raise ValueError("拟合矩阵奇异：控制点可能共线或分布过窄")
        aug[col], aug[pivot] = aug[pivot], aug[col]
        pv = aug[col][col]
        for j in range(col, n + 1):
            aug[col][j] /= pv
        for r in range(n):
            if r == col:
                continue
            factor = aug[r][col]
            for j in range(col, n + 1):
                aug[r][j] -= factor * aug[col][j]
    return [aug[i][n] for i in range(n)]


def fit_plane(points_xy: Sequence[tuple[float, float]], values: Sequence[float]) -> Plane:
    if len(points_xy) < 3:
        raise ValueError("平面拟合至少需要 3 个控制点")
    sxx = syy = sxy = sx = sy = 0.0
    sxz = syz = sz = 0.0
    n = float(len(points_xy))
    for (x, y), z in zip(points_xy, values):
        sxx += x * x
        syy += y * y
        sxy += x * y
        sx += x
        sy += y
        sxz += x * z
        syz += y * z
        sz += z
    coeff = solve_linear_system(
        [[sxx, sxy, sx], [sxy, syy, sy], [sx, sy, n]],
        [sxz, syz, sz],
    )
    return Plane(*coeff)


def _cross(o: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def convex_hull(points: Sequence[tuple[float, float]]) -> list[tuple[float, float]]:
    pts = sorted(set((float(x), float(y)) for x, y in points))
    if len(pts) <= 1:
        return pts

    lower: list[tuple[float, float]] = []
    for p in pts:
        while len(lower) >= 2 and _cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: list[tuple[float, float]] = []
    for p in reversed(pts):
        while len(upper) >= 2 and _cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def polygon_area(poly: Sequence[tuple[float, float]]) -> float:
    if len(poly) < 3:
        return 0.0
    s = 0.0
    for i, (x1, y1) in enumerate(poly):
        x2, y2 = poly[(i + 1) % len(poly)]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def point_in_polygon_or_boundary(point: tuple[float, float], poly: Sequence[tuple[float, float]]) -> bool:
    if len(poly) < 3:
        return False
    x, y = point
    inside = False
    for i, (x1, y1) in enumerate(poly):
        x2, y2 = poly[(i + 1) % len(poly)]
        if point_to_segment_distance(point, (x1, y1), (x2, y2)) < HULL_BOUNDARY_TOLERANCE:
            return True
        if ((y1 > y) != (y2 > y)) and (x < (x2 - x1) * (y - y1) / (y2 - y1) + x1):
            inside = not inside
    return inside


def point_to_segment_distance(p, a, b) -> float:
    px, py = p
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    if isclose(dx, 0.0) and isclose(dy, 0.0):
        return hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    qx, qy = ax + t * dx, ay + t * dy
    return hypot(px - qx, py - qy)


def _point_hull_info(point: tuple[float, float], poly: Sequence[tuple[float, float]]) -> tuple[bool, float]:
    """返回 (inside, distance) 在一次凸包遍历中同时计算。"""
    if not poly:
        return False, float("inf")
    if len(poly) < 3:
        if len(poly) == 1:
            return False, hypot(point[0] - poly[0][0], point[1] - poly[0][1])
        # len == 2: just segment distance
        return False, point_to_segment_distance(point, poly[0], poly[1])
    x, y = point
    inside = False
    min_dist = float("inf")
    for i, (x1, y1) in enumerate(poly):
        x2, y2 = poly[(i + 1) % len(poly)]
        d = point_to_segment_distance(point, (x1, y1), (x2, y2))
        if d < min_dist:
            min_dist = d
        if d < HULL_BOUNDARY_TOLERANCE:
            inside = True
        if ((y1 > y) != (y2 > y)) and (x < (x2 - x1) * (y - y1) / (y2 - y1) + x1):
            inside = not inside
    return inside, 0.0 if inside else min_dist


def point_to_polygon_distance(point: tuple[float, float], poly: Sequence[tuple[float, float]]) -> float:
    _, d = _point_hull_info(point, poly)
    return d


def idw_egm(x: float, y: float, grid: Sequence[tuple[float, float, float]], power: float = 2.0, k: int = 8) -> float:
    if not grid:
        raise ValueError("EGM 模型格网为空")
    distances = []
    for gx, gy, n in grid:
        d = hypot(x - gx, y - gy)
        if d < IDW_NEAR_ZERO:
            return n
        distances.append((d, n))
    distances.sort(key=lambda item: item[0])
    selected = distances[: max(1, min(k, len(distances)))]
    sw = sv = 0.0
    for d, n in selected:
        w = 1.0 / (d**power)
        sw += w
        sv += w * n
    return sv / sw


def enrich_egm(points: Sequence[PointRecord], grid: Sequence[tuple[float, float, float]] | None) -> list[PointRecord]:
    if grid is None:
        return list(points)
    out = []
    for p in points:
        if p.n_egm is not None:
            out.append(p)
        else:
            out.append(PointRecord(p.id, p.x, p.y, p.h, p.h85, idw_egm(p.x, p.y, grid)))
    return out


def fit_height_model(
    controls: Sequence[PointRecord],
    decay_distance: float | None = None,
    clamp_margin: float | None = 0.03,
) -> HeightModel:
    if len(controls) < 3:
        raise ValueError("至少需要 3 个控制点；4 个控制点更适合做平面拟合和粗略检核")
    for p in controls:
        if p.n_egm is None:
            raise ValueError(f"控制点 {p.id} 缺少 EGM 模型值 N")
    cx = mean([p.x for p in controls])
    cy = mean([p.y for p in controls])
    centered_xy = [(p.x - cx, p.y - cy) for p in controls]
    residuals = [residual_of(p) for p in controls]
    centered_plane = fit_plane(centered_xy, residuals)
    # 转回原坐标系，方便统一预测。
    plane = Plane(centered_plane.a, centered_plane.b, centered_plane.c - centered_plane.a * cx - centered_plane.b * cy)
    hull = convex_hull([(p.x, p.y) for p in controls])
    area = polygon_area(hull)
    if decay_distance is None:
        xs = [p.x for p in controls]
        ys = [p.y for p in controls]
        diag = hypot(max(xs) - min(xs), max(ys) - min(ys))
        decay_distance = max(diag / 2.0, 1.0)

    control_results = []
    fit_errors = []
    for p, r in zip(controls, residuals):
        corr = plane.predict(p.x, p.y)
        err = corr - r
        fit_errors.append(err)
        control_results.append({
            "id": p.id,
            "x": p.x,
            "y": p.y,
            "h": p.h,
            "N_egm": p.n_egm,
            "H85_known": p.h85,
            "H_egm": p.h - p.n_egm,
            "residual": r,
            "plane_correction": corr,
            "fit_error": err,
        })

    loo_results = leave_one_out(controls)
    loo_plane_errors = [row["plane_error"] for row in loo_results if row["plane_error"] is not None]
    loo_mean_errors = [row["mean_error"] for row in loo_results]

    diagnostics = {
        "control_count": len(controls),
        "residual_mean": mean(residuals),
        "residual_min": min(residuals),
        "residual_max": max(residuals),
        "residual_range": max(residuals) - min(residuals),
        "plane_a_m_per_m": plane.a,
        "plane_b_m_per_m": plane.b,
        "plane_c_m": plane.c,
        "slope_mm_per_km_x": plane.a * 1_000_000.0,
        "slope_mm_per_km_y": plane.b * 1_000_000.0,
        "slope_total_mm_per_km": hypot(plane.a, plane.b) * 1_000_000.0,
        "fit_rmse": rmse(fit_errors),
        "fit_max_abs_error": max(abs(e) for e in fit_errors),
        "loo_plane_rmse": rmse(loo_plane_errors) if loo_plane_errors else None,
        "loo_mean_rmse": rmse(loo_mean_errors) if loo_mean_errors else None,
        "hull_area": area,
        "decay_distance": decay_distance,
        "clamp_margin": clamp_margin,
        "geometry_warning": geometry_warning(controls, hull),
    }
    return HeightModel(
        plane=plane,
        residual_mean=mean(residuals),
        residual_min=min(residuals),
        residual_max=max(residuals),
        center_x=cx,
        center_y=cy,
        hull=hull,
        decay_distance=decay_distance,
        clamp_margin=clamp_margin,
        diagnostics=diagnostics,
        control_results=control_results,
        loo_results=loo_results,
    )


def leave_one_out(controls: Sequence[PointRecord]) -> list[dict]:
    rows = []
    for i, test in enumerate(controls):
        train = [p for j, p in enumerate(controls) if j != i]
        r_train = [residual_of(p) for p in train]
        r_test = residual_of(test)
        pred_mean = mean(r_train)
        mean_error = pred_mean - r_test
        plane_error = None
        pred_plane = None
        if len(train) >= 3:
            try:
                plane = fit_plane([(p.x, p.y) for p in train], r_train)
                pred_plane = plane.predict(test.x, test.y)
                plane_error = pred_plane - r_test
            except ValueError:
                pass
        rows.append({
            "id": test.id,
            "actual_residual": r_test,
            "pred_mean": pred_mean,
            "mean_error": mean_error,
            "pred_plane": pred_plane,
            "plane_error": plane_error,
        })
    return rows


def rmse(errors: Sequence[float]) -> float:
    if not errors:
        return 0.0
    return sqrt(sum(e * e for e in errors) / len(errors))


def geometry_warning(controls: Sequence[PointRecord], hull: Sequence[tuple[float, float]]) -> str:
    if len(hull) < 3:
        return "严重：控制点近似共线，平面外推不可靠"
    xs = [p.x for p in controls]
    ys = [p.y for p in controls]
    width = max(xs) - min(xs)
    height = max(ys) - min(ys)
    short = min(width, height)
    long = max(width, height)
    if short <= 0 or long / max(short, IDW_NEAR_ZERO) > GEOMETRY_ASPECT_LIMIT:
        return "警告：控制点范围狭长，垂直于长轴方向约束较弱"
    return "正常"


def reliability_label(inside: bool, d: float, clamped: bool, model: HeightModel) -> str:
    if inside and not clamped:
        return "较高"
    if inside and clamped:
        return "中"
    ratio = d / max(model.decay_distance, IDW_NEAR_ZERO)
    if ratio <= RELIABILITY_RATIO_MID and not clamped:
        return "中"
    if ratio <= RELIABILITY_RATIO_LOW:
        return "较低"
    return "低"


def predict_points(points: Sequence[PointRecord], model: HeightModel) -> list[dict]:
    results = []
    lo = model.residual_min - model.clamp_margin if model.clamp_margin is not None else None
    hi = model.residual_max + model.clamp_margin if model.clamp_margin is not None else None
    for p in points:
        if p.n_egm is None:
            raise ValueError(f"测量点 {p.id} 缺少 EGM 模型值 N")
        h_egm = p.h - p.n_egm
        corr_plane = model.plane.predict(p.x, p.y)
        inside, d = _point_hull_info((p.x, p.y), model.hull)
        weight = 1.0 if inside else exp(-d / model.decay_distance)
        corr_blended = weight * corr_plane + (1.0 - weight) * model.residual_mean
        corr_final = corr_blended
        clamped = False
        if lo is not None and hi is not None:
            if corr_final < lo:
                corr_final = lo
                clamped = True
            elif corr_final > hi:
                corr_final = hi
                clamped = True
        h85_final = h_egm + corr_final
        check_error = None if p.h85 is None else h85_final - p.h85
        results.append({
            "id": p.id,
            "x": p.x,
            "y": p.y,
            "h": p.h,
            "N_egm": p.n_egm,
            "H_egm": h_egm,
            "correction_mean": model.residual_mean,
            "correction_plane_raw": corr_plane,
            "inside_hull": inside,
            "outside_distance": d,
            "weight_plane": weight,
            "correction_blended": corr_blended,
            "correction_clamped": clamped,
            "correction_final": corr_final,
            "H85_final": h85_final,
            "H85_known": p.h85,
            "check_error": check_error,
            "reliability": reliability_label(inside, d, clamped, model),
        })
    return results
