from __future__ import annotations

import math

# CGCS2000 椭球参数。CGCS2000 与 GRS80 参数基本一致。
CGCS2000_A = 6378137.0
CGCS2000_F = 1.0 / 298.257222101

_CGCS2000_E2 = 2 * CGCS2000_F - CGCS2000_F * CGCS2000_F
_CGCS2000_EP2 = _CGCS2000_E2 / (1 - _CGCS2000_E2)
_CGCS2000_E1 = (1 - math.sqrt(1 - _CGCS2000_E2)) / (1 + math.sqrt(1 - _CGCS2000_E2))
_CGCS2000_MU_DENOM = CGCS2000_A * (1 - _CGCS2000_E2 / 4 - 3 * _CGCS2000_E2 * _CGCS2000_E2 / 64 - 5 * _CGCS2000_E2 ** 3 / 256)
_CGCS2000_J1 = 3 * _CGCS2000_E1 / 2 - 27 * _CGCS2000_E1 ** 3 / 32
_CGCS2000_J2 = 21 * _CGCS2000_E1 * _CGCS2000_E1 / 16 - 55 * _CGCS2000_E1 ** 4 / 32
_CGCS2000_J3 = 151 * _CGCS2000_E1 ** 3 / 96
_CGCS2000_J4 = 1097 * _CGCS2000_E1 ** 4 / 512


def cgcs2000_gauss3_to_lonlat(
    easting: float,
    northing: float,
    central_meridian: float,
    false_easting: float = 500000.0,
    false_northing: float = 0.0,
) -> tuple[float, float]:
    """CGCS2000 高斯-克吕格/横轴墨卡托 3度带反算经纬度。

    参数：
    - easting: 东坐标，通常含 500000m 假东。
    - northing: 北坐标。
    - central_meridian: 中央经线，单位度，例如 108。
    - false_easting: 假东，国内 3度带常用 500000m；若坐标已去掉假东则填 0。
    - false_northing: 假北，北半球通常 0。

    返回：(lon, lat)，单位度。

    该实现按比例因子 k0=1 的高斯-克吕格反算，适合国内常见 CGCS2000 3度带工程坐标。
    """
    a = CGCS2000_A
    x = northing - false_northing
    y = easting - false_easting
    lon0 = math.radians(central_meridian)

    mu = x / _CGCS2000_MU_DENOM
    fp = (
        mu
        + _CGCS2000_J1 * math.sin(2 * mu)
        + _CGCS2000_J2 * math.sin(4 * mu)
        + _CGCS2000_J3 * math.sin(6 * mu)
        + _CGCS2000_J4 * math.sin(8 * mu)
    )

    sin_fp = math.sin(fp)
    cos_fp = math.cos(fp)
    tan_fp = math.tan(fp)

    c1 = _CGCS2000_EP2 * cos_fp * cos_fp
    t1 = tan_fp * tan_fp
    n1 = a / math.sqrt(1 - _CGCS2000_E2 * sin_fp * sin_fp)
    r1 = a * (1 - _CGCS2000_E2) / (1 - _CGCS2000_E2 * sin_fp * sin_fp) ** 1.5
    d = y / n1

    lat = fp - (n1 * tan_fp / r1) * (
        d * d / 2
        - (5 + 3 * t1 + 10 * c1 - 4 * c1 * c1 - 9 * _CGCS2000_EP2) * d**4 / 24
        + (61 + 90 * t1 + 298 * c1 + 45 * t1 * t1 - 252 * _CGCS2000_EP2 - 3 * c1 * c1) * d**6 / 720
    )
    lon = lon0 + (
        d
        - (1 + 2 * t1 + c1) * d**3 / 6
        + (5 - 2 * c1 + 28 * t1 - 3 * c1 * c1 + 8 * _CGCS2000_EP2 + 24 * t1 * t1) * d**5 / 120
    ) / cos_fp

    return math.degrees(lon), math.degrees(lat)
