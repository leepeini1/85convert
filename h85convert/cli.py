from __future__ import annotations

import argparse
from pathlib import Path

from typing import Sequence

from .core import (
    FIT_MAX_ABS_CRITICAL,
    FIT_RMSE_CRITICAL,
    GEOMETRY_ASPECT_LIMIT,
    LOO_MEAN_IMPROVEMENT_RATIO,
    LOO_RMSE_CRITICAL,
    LOW_RELIABILITY_RATIO,
    RELIABILITY_RATIO_MID,
    RESIDUAL_RANGE_CRITICAL,
    ConversionConfig,
    PointRecord,
    enrich_egm,
    fit_height_model,
    predict_points,
)
from .crs import cgcs2000_gauss3_to_lonlat
from .geoid_pgm import PgmGeoid, read_pgm_geoid
from .io import (
    build_height_difference_rows,
    read_egm_grid,
    read_points,
    write_cass_dat,
    write_chinese_csv,
    write_docx_report,
    write_dict_csv,
    write_json,
    write_xlsx,
)


RESULT_COLUMNS_CN = [
    ("id", "点号"),
    ("x", "X坐标/经度"),
    ("y", "Y坐标/纬度"),
    ("h", "原始大地高"),
    ("N_egm", "EGM高程异常N"),
    ("H_egm", "EGM初算高程"),
    ("correction_mean", "平均改正数"),
    ("correction_plane_raw", "平面改正数"),
    ("inside_hull", "是否在控制范围内"),
    ("outside_distance", "控制范围外距离"),
    ("weight_plane", "平面改正权重"),
    ("correction_final", "最终改正数"),
    ("H85_final", "转换后85高程"),
    ("height_difference", "85高程减原始大地高"),
    ("H85_known", "已知85高程"),
    ("check_error", "检查误差"),
    ("reliability", "可靠性等级"),
]

CONTROL_COLUMNS_CN = [
    ("id", "点号"),
    ("x", "X坐标/经度"),
    ("y", "Y坐标/纬度"),
    ("h", "原始大地高"),
    ("N_egm", "EGM高程异常N"),
    ("H85_known", "已知85高程"),
    ("H_egm", "EGM初算高程"),
    ("residual", "控制点残差"),
    ("plane_correction", "平面拟合改正数"),
    ("fit_error", "内符合残差"),
]

LOO_COLUMNS_CN = [
    ("id", "点号"),
    ("actual_residual", "实际残差"),
    ("pred_mean", "平均改正预测"),
    ("mean_error", "平均改正误差"),
    ("pred_plane", "平面改正预测"),
    ("plane_error", "平面改正误差"),
]

DIFFERENCE_COLUMNS_CN = [
    ("id", "点号"),
    ("x", "X坐标/经度"),
    ("y", "Y坐标/纬度"),
    ("h", "原始大地高"),
    ("H85_final", "转换后85高程"),
    ("height_difference", "85高程减原始大地高"),
    ("N_egm", "EGM高程异常N"),
    ("correction_final", "最终改正数"),
    ("inside_hull", "是否在控制范围内"),
    ("outside_distance", "控制范围外距离"),
    ("reliability", "可靠性等级"),
]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="h85convert",
        description="EGM2008 初步转换 + 控制点平面拟合/外推衰减/限幅，批量转 85 高程。",
    )
    p.add_argument("--points", required=True, help="待转换测量点 CSV/DAT：id,x,y,h[,N_egm]；可有表头")
    p.add_argument("--controls", required=True, help="控制点 CSV/DAT：id,x,y,h,H85[,N_egm]；可有表头")
    p.add_argument("--egm", help="EGM 模型格网 CSV：x,y,N_egm 或 lon,lat,N。若输入点已有 N_egm，可不填")
    p.add_argument("--pgm", help="GeographicLib/EGM2008 PGM 模型文件，例如 egm2008-1.pgm 或 egm2008-5.pgm")
    p.add_argument("--coord-type", choices=["xy", "lonlat", "cgcs2000-gauss3"], default="xy", help="输入点坐标类型。pgm+经纬度用 lonlat；pgm+CGCS2000三度带用 cgcs2000-gauss3；默认 xy")
    p.add_argument("--central-meridian", type=float, help="CGCS2000 高斯3度带中央经线，单位度，例如 108。配合 --coord-type cgcs2000-gauss3 使用")
    p.add_argument("--false-easting", type=float, default=500000.0, help="高斯投影假东，默认 500000m；若坐标已去掉假东则填 0")
    p.add_argument("--false-northing", type=float, default=0.0, help="高斯投影假北，北半球通常 0")
    p.add_argument("--from-crs", help="输入 x/y 坐标的 EPSG/PROJ CRS，例如 EPSG:4547。配合 --pgm 把其他投影坐标转经纬度；需要安装 pyproj")
    p.add_argument("--out-dir", default="h85_output", help="输出目录，默认 h85_output")
    p.add_argument("--decay-distance", type=float, default=None, help="凸包外平面权重衰减距离，单位同坐标，默认=控制点包围盒对角线/2")
    p.add_argument("--clamp-margin", type=float, default=0.03, help="改正数限幅余量，默认 0.03m；设为负数表示不限制")
    return p


def enrich_from_pgm(
    points: Sequence[PointRecord],
    pgm_path: str,
    coord_type: str = "xy",
    from_crs: str | None = None,
    central_meridian: float | None = None,
    false_easting: float = 500000.0,
    false_northing: float = 0.0,
    geoid: PgmGeoid | None = None,
) -> list[PointRecord]:
    if geoid is None:
        geoid = read_pgm_geoid(pgm_path)
    transformer = None
    if coord_type == "xy":
        if not from_crs:
            raise ValueError("使用 --pgm 且输入为普通 x/y 投影坐标时，必须提供 --from-crs；若是CGCS2000三度带，请用 --coord-type cgcs2000-gauss3 --central-meridian 108")
        try:
            from pyproj import Transformer
        except Exception as exc:
            raise ValueError("--from-crs 需要 pyproj。请先安装：python3 -m pip install pyproj") from exc
        transformer = Transformer.from_crs(from_crs, "EPSG:4326", always_xy=True)
    elif coord_type == "cgcs2000-gauss3" and central_meridian is None:
        raise ValueError("--coord-type cgcs2000-gauss3 必须提供 --central-meridian，例如 108")
    out = []
    for p in points:
        if p.n_egm is not None:
            out.append(p)
            continue
        if coord_type == "lonlat":
            lon, lat = p.x, p.y
        elif coord_type == "cgcs2000-gauss3":
            lon, lat = cgcs2000_gauss3_to_lonlat(
                p.x,
                p.y,
                central_meridian,
                false_easting=false_easting,
                false_northing=false_northing,
            )
        else:
            lon, lat = transformer.transform(p.x, p.y)
        out.append(PointRecord(p.id, p.x, p.y, p.h, p.h85, geoid.height(lon, lat)))
    return out


def report_text(model, point_results) -> str:
    d = model.diagnostics
    assessment = assess_reliability(model, point_results)
    outside = [r for r in point_results if not r["inside_hull"]]
    low = [r for r in point_results if r["reliability"] in {"低", "较低"}]
    clamped = [r for r in point_results if r["correction_clamped"]]
    lines = []
    lines.append("85 高程转换可靠性分析报告")
    lines.append("")
    lines.append("一、结论")
    lines.append(f"本次转换结论: {assessment['verdict']}")
    lines.append(f"结论说明: {assessment['summary']}")
    lines.append("主要原因:")
    for reason in assessment["reasons"]:
        lines.append(f"- {reason}")
    lines.append("")
    lines.append("参考阈值:")
    for threshold in assessment["thresholds"]:
        lines.append(f"- {threshold}")
    lines.append("")
    lines.append("二、模型公式")
    lines.append("H85 = h - N_EGM2008 + correction_final")
    lines.append("correction_plane = a*x + b*y + c")
    lines.append("凸包内 correction_final = correction_plane；凸包外按距离衰减到平均残差，并进行限幅。")
    lines.append("")
    lines.append("三、控制点与拟合参数")
    lines.append(f"控制点数量: {d['control_count']}")
    lines.append(f"平均残差: {d['residual_mean']:.4f} m")
    lines.append(f"残差范围: {d['residual_min']:.4f} ~ {d['residual_max']:.4f} m，极差 {d['residual_range']:.4f} m")
    lines.append(f"平面参数 a,b,c: {d['plane_a_m_per_m']:.12g}, {d['plane_b_m_per_m']:.12g}, {d['plane_c_m']:.6f}")
    lines.append(f"总倾斜量: {d['slope_total_mm_per_km']:.3f} mm/km")
    lines.append(f"控制点凸包面积: {d['hull_area']:.3f}")
    lines.append(f"几何分布判断: {d['geometry_warning']}")
    lines.append("")
    lines.append("四、精度检核")
    lines.append(f"控制点内符合 RMSE: {d['fit_rmse']:.4f} m")
    lines.append(f"控制点最大内符合残差: {d['fit_max_abs_error']:.4f} m")
    if d['loo_plane_rmse'] is not None:
        lines.append(f"留一检核-平面 RMSE: {d['loo_plane_rmse']:.4f} m")
    lines.append(f"留一检核-平均改正 RMSE: {d['loo_mean_rmse']:.4f} m")
    lines.append("说明：只有 4 个控制点时，留一检核只是风险提示，不能等同严密精度评定。")
    lines.append("")
    lines.append("五、外推风险")
    lines.append(f"测量点总数: {len(point_results)}")
    lines.append(f"控制点凸包外测点数: {len(outside)}")
    lines.append(f"可靠性为低/较低的测点数: {len(low)}")
    lines.append(f"触发改正数限幅的测点数: {len(clamped)}")
    if outside:
        max_d = max(r["outside_distance"] for r in outside)
        lines.append(f"最大凸包外距离: {max_d:.3f}")
    lines.append("")
    lines.append("六、图表说明")
    lines.append("残差图表数据见 Word 报告和 高程转换成果.xlsx；重点查看控制点残差、内符合残差、留一检核误差和低可靠性点数量。")
    lines.append("如果控制点残差图表中个别点明显偏大，优先检查该控制点坐标、高程、点号匹配和EGM值。")
    lines.append("")
    lines.append("七、建议")
    if d['control_count'] <= 4:
        lines.append("当前控制点较少，不建议使用二次曲面、高阶曲面、样条或 Kriging。")
    if outside:
        lines.append("存在控制范围外测点，软件已采用平面改正向平均残差衰减的方法降低外推误差。")
    if clamped:
        lines.append("部分测点触发限幅，说明平面外推改正数可能偏大，建议增加外围控制点复核。")
    if d['loo_plane_rmse'] is not None and d['loo_plane_rmse'] > d['loo_mean_rmse'] * LOO_MEAN_IMPROVEMENT_RATIO:
        lines.append("留一检核显示平面模型不一定优于平均改正，可考虑改用平均残差方案或增加控制点。")
    lines.append("关键成果见 高程转换成果_中文.csv、输入点高差对比.xlsx、南方CASS_85高程.dat；控制点残差见 控制点残差_中文.csv；留一检核见 留一检核_中文.csv。")
    return "\n".join(lines) + "\n"


def _fmt_m(value) -> str:
    return "无" if value is None else f"{value:.4f} m"


def assess_reliability(model, point_results) -> dict:
    d = model.diagnostics
    total = max(len(point_results), 1)
    outside = [r for r in point_results if not r["inside_hull"]]
    low = [r for r in point_results if r["reliability"] in {"低", "较低"}]
    clamped = [r for r in point_results if r["correction_clamped"]]
    critical = []
    warnings = []

    if d["fit_rmse"] > FIT_RMSE_CRITICAL:
        critical.append(f"控制点内符合 RMSE 为 {_fmt_m(d['fit_rmse'])}，超过 {FIT_RMSE_CRITICAL} m。")
    if d["fit_max_abs_error"] > FIT_MAX_ABS_CRITICAL:
        critical.append(f"控制点最大内符合残差为 {_fmt_m(d['fit_max_abs_error'])}，超过 {FIT_MAX_ABS_CRITICAL} m。")
    if d["residual_range"] > RESIDUAL_RANGE_CRITICAL:
        critical.append(f"控制点残差极差为 {_fmt_m(d['residual_range'])}，超过 {RESIDUAL_RANGE_CRITICAL} m。")
    if d["loo_plane_rmse"] is not None and d["loo_plane_rmse"] > LOO_RMSE_CRITICAL:
        critical.append(f"留一检核平面 RMSE 为 {_fmt_m(d['loo_plane_rmse'])}，超过 {LOO_RMSE_CRITICAL} m。")
    if "严重" in d["geometry_warning"]:
        critical.append(d["geometry_warning"])

    if d["control_count"] < 4:
        warnings.append("控制点少于4个，缺少稳定的冗余检核。")
    elif d["control_count"] <= 4:
        warnings.append("控制点数量较少，留一检核只能作为风险提示。")
    if d["residual_range"] > RESIDUAL_RANGE_CRITICAL / 2:
        warnings.append(f"控制点残差极差为 {_fmt_m(d['residual_range'])}，建议复核控制点质量。")
    if d["loo_plane_rmse"] is not None and d["loo_mean_rmse"] is not None and d["loo_plane_rmse"] > d["loo_mean_rmse"] * LOO_MEAN_IMPROVEMENT_RATIO:
        warnings.append("留一检核显示平面模型不明显优于平均改正，建议增加控制点或复核控制点。")
    if d["geometry_warning"] != "正常":
        warnings.append(d["geometry_warning"])
    if len(outside) > 0:
        warnings.append(f"{len(outside)}/{len(point_results)} 个测量点位于控制点范围外。")
    if len(low) / total > LOW_RELIABILITY_RATIO:
        warnings.append(f"低/较低可靠性点占比 {len(low)}/{len(point_results)}，外推风险较高。")
    if clamped:
        warnings.append(f"{len(clamped)} 个点触发改正数限幅，说明局部外推改正可能偏大。")

    if critical:
        verdict = "不建议直接采用"
        summary = "关键精度指标超过建议阈值，应先复核控制点、坐标系统、中央经线/假东、EGM模型或增加控制点后重算。"
        reasons = critical + warnings
    elif warnings:
        verdict = "谨慎采用，建议复核"
        summary = "未触发硬性不建议阈值，但存在控制点少、外推或几何分布等风险。"
        reasons = warnings
    else:
        verdict = "可采用"
        summary = "控制点拟合、留一检核和外推风险均未触发主要风险阈值。"
        reasons = ["主要质量指标在建议阈值内。"]

    return {
        "verdict": verdict,
        "summary": summary,
        "reasons": reasons,
        "thresholds": [
            f"控制点内符合 RMSE > {FIT_RMSE_CRITICAL} m：不建议直接采用。",
            f"控制点最大内符合残差 > {FIT_MAX_ABS_CRITICAL} m：不建议直接采用。",
            f"留一检核平面 RMSE > {LOO_RMSE_CRITICAL} m：不建议直接采用。",
            f"控制点残差极差 > {RESIDUAL_RANGE_CRITICAL} m：不建议直接采用。",
            "低/较低可靠性点较多或大量点在控制范围外：建议增加外围控制点复核。",
            "以上阈值为工程质量提示，不替代项目规范或当地测绘主管部门要求。",
        ],
    }


def bar_text(value: float, max_value: float, width: int = 24) -> str:
    if max_value <= 0:
        return ""
    n = int(round(abs(value) / max_value * width))
    return "#" * max(1, n) if value != 0 else ""


def build_docx_report_sections(model, point_results) -> list[dict]:
    d = model.diagnostics
    assessment = assess_reliability(model, point_results)
    outside = [r for r in point_results if not r["inside_hull"]]
    low = [r for r in point_results if r["reliability"] in {"低", "较低"}]
    clamped = [r for r in point_results if r["correction_clamped"]]
    max_fit = max((abs(r["fit_error"]) for r in model.control_results), default=0.0)
    residual_chart = [["控制点", "残差(m)", "内符合残差(m)", "残差示意"]]
    for row in model.control_results:
        residual_chart.append([
            row["id"],
            f"{row['residual']:.4f}",
            f"{row['fit_error']:.4f}",
            bar_text(row["fit_error"], max_fit),
        ])
    risk_table = [
        ["项目", "数量/数值", "说明"],
        ["测量点总数", len(point_results), "参与转换的输入点数量"],
        ["控制范围外点数", len(outside), "越多说明外推风险越高"],
        ["低/较低可靠性点数", len(low), "建议逐点复核"],
        ["触发限幅点数", len(clamped), "说明平面外推改正可能偏大"],
    ]
    metric_table = [
        ["指标", "数值", "建议判断"],
        ["控制点数量", d["control_count"], "建议4个或更多，且包围测区"],
        ["残差极差", _fmt_m(d["residual_range"]), ">0.20 m 不建议直接采用"],
        ["控制点内符合RMSE", _fmt_m(d["fit_rmse"]), ">0.05 m 不建议直接采用"],
        ["最大内符合残差", _fmt_m(d["fit_max_abs_error"]), ">0.10 m 不建议直接采用"],
        ["留一检核平面RMSE", _fmt_m(d["loo_plane_rmse"]), ">0.10 m 不建议直接采用"],
        ["几何分布判断", d["geometry_warning"], "异常时建议增加控制点"],
    ]
    return [
        {
            "title": "85高程转换可靠性分析报告",
            "paragraphs": [
                f"本次转换结论：{assessment['verdict']}",
                f"结论说明：{assessment['summary']}",
            ],
        },
        {
            "title": "主要风险原因",
            "lines": [f"- {reason}" for reason in assessment["reasons"]],
        },
        {
            "title": "建议阈值",
            "lines": [f"- {line}" for line in assessment["thresholds"]],
        },
        {
            "title": "关键指标汇总表",
            "tables": [metric_table],
        },
        {
            "title": "控制点残差图表",
            "paragraphs": ["下表用 # 号表示内符合残差相对大小。某个控制点明显偏长时，优先复核该控制点坐标、高程、点号匹配和EGM值。"],
            "tables": [residual_chart],
        },
        {
            "title": "外推风险统计图表",
            "tables": [risk_table],
        },
        {
            "title": "处理建议",
            "lines": [
                "- 如果结论为“不建议直接采用”，请先检查中央经线、假东、坐标顺序、EGM模型和控制点高程。",
                "- 如果控制范围外点较多，建议增加测区外围控制点后重新计算。",
                "- 如果只有3到4个控制点，不建议使用高阶曲面；应优先增加控制点。",
                "- 最终采用标准应服从项目技术设计书、验收规范和当地测绘主管部门要求。",
            ],
        },
    ]


def rows_for_xlsx(rows: list[dict], columns: list[tuple[str, str]]) -> list[list[object]]:
    return [[title for _, title in columns]] + [[row.get(key) for key, _ in columns] for row in rows]


def diagnostics_rows(diagnostics: dict) -> list[list[object]]:
    names = {
        "control_count": "控制点数量",
        "residual_mean": "平均残差",
        "residual_min": "最小残差",
        "residual_max": "最大残差",
        "residual_range": "残差极差",
        "plane_a_m_per_m": "平面参数a",
        "plane_b_m_per_m": "平面参数b",
        "plane_c_m": "平面参数c",
        "slope_mm_per_km_x": "X方向倾斜(mm/km)",
        "slope_mm_per_km_y": "Y方向倾斜(mm/km)",
        "slope_total_mm_per_km": "总倾斜(mm/km)",
        "fit_rmse": "控制点内符合RMSE",
        "fit_max_abs_error": "控制点最大内符合残差",
        "loo_plane_rmse": "留一检核平面RMSE",
        "loo_mean_rmse": "留一检核平均改正RMSE",
        "hull_area": "控制点凸包面积",
        "decay_distance": "外推衰减距离",
        "clamp_margin": "改正数限幅余量",
        "geometry_warning": "控制点几何分布判断",
    }
    rows = [["指标", "数值"]]
    for key, value in diagnostics.items():
        rows.append([names.get(key, key), value])
    return rows


def write_user_outputs(out_dir: Path, results: list[dict], model) -> None:
    diff_rows = build_height_difference_rows(results)
    rows_cn = []
    for row, diff_row in zip(results, diff_rows):
        merged = dict(row)
        merged["height_difference"] = diff_row["height_difference"]
        rows_cn.append(merged)

    write_chinese_csv(out_dir / "高程转换成果_中文.csv", rows_cn, RESULT_COLUMNS_CN)
    write_chinese_csv(out_dir / "控制点残差_中文.csv", model.control_results, CONTROL_COLUMNS_CN)
    write_chinese_csv(out_dir / "留一检核_中文.csv", model.loo_results, LOO_COLUMNS_CN)
    write_chinese_csv(out_dir / "输入点高差对比_中文.csv", diff_rows, DIFFERENCE_COLUMNS_CN)
    write_cass_dat(out_dir / "南方CASS_85高程.dat", results)
    write_xlsx(
        out_dir / "输入点高差对比.xlsx",
        [("输入点高差对比", rows_for_xlsx(diff_rows, DIFFERENCE_COLUMNS_CN))],
    )
    write_xlsx(
        out_dir / "高程转换成果.xlsx",
        [
            ("转换成果", rows_for_xlsx(rows_cn, RESULT_COLUMNS_CN)),
            ("控制点残差", rows_for_xlsx(model.control_results, CONTROL_COLUMNS_CN)),
            ("留一检核", rows_for_xlsx(model.loo_results, LOO_COLUMNS_CN)),
            ("模型诊断", diagnostics_rows(model.diagnostics)),
        ],
    )
    write_docx_report(out_dir / "可靠性分析报告.docx", build_docx_report_sections(model, results))


def run_conversion(cfg: ConversionConfig, progress=None) -> tuple[int, int, int]:
    def step(percent: int, message: str) -> None:
        if progress:
            progress(percent, message)

    out_dir = Path(cfg.out_dir)
    step(5, "读取控制点文件...")
    controls = read_points(cfg.controls, "control")
    step(12, "读取测量点文件...")
    points = read_points(cfg.points, "survey")
    if cfg.egm and cfg.pgm:
        raise ValueError("--egm CSV 和 --pgm 模型不能同时使用，请二选一")
    step(20, "读取EGM模型或输入点已有N_egm...")
    grid = read_egm_grid(cfg.egm) if cfg.egm else None
    if cfg.pgm:
        pgm_geoid = read_pgm_geoid(cfg.pgm)
        step(30, "从PGM模型计算控制点N_egm...")
        controls = enrich_from_pgm(
            controls, cfg.pgm, cfg.coord_type, cfg.from_crs,
            cfg.central_meridian, cfg.false_easting, cfg.false_northing,
            geoid=pgm_geoid,
        )
        step(42, "从PGM模型计算测量点N_egm...")
        points = enrich_from_pgm(
            points, cfg.pgm, cfg.coord_type, cfg.from_crs,
            cfg.central_meridian, cfg.false_easting, cfg.false_northing,
            geoid=pgm_geoid,
        )
    else:
        controls = enrich_egm(controls, grid)
        points = enrich_egm(points, grid)
    clamp = None if cfg.clamp_margin is not None and cfg.clamp_margin < 0 else cfg.clamp_margin
    step(58, "拟合控制点残差平面...")
    model = fit_height_model(controls, decay_distance=cfg.decay_distance, clamp_margin=clamp)
    step(70, "转换测量点并计算可靠性...")
    results = predict_points(points, model)

    out_dir.mkdir(parents=True, exist_ok=True)
    step(80, "写出CSV和JSON成果...")
    write_dict_csv(out_dir / "converted_points.csv", results)
    write_dict_csv(out_dir / "control_residuals.csv", model.control_results)
    write_dict_csv(out_dir / "loo_check.csv", model.loo_results)
    write_json(out_dir / "model_diagnostics.json", model.diagnostics)
    step(88, "写出中文表格、Excel和CASS DAT...")
    write_user_outputs(out_dir, results, model)
    step(95, "写出可靠性分析报告...")
    (out_dir / "reliability_report.txt").write_text(report_text(model, results), encoding="utf-8")
    step(100, "转换完成。")
    return len(results), len(controls), sum(1 for r in results if not r["inside_hull"])


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    cfg = ConversionConfig(
        points=args.points, controls=args.controls, out_dir=args.out_dir,
        egm=args.egm, pgm=args.pgm, coord_type=args.coord_type,
        from_crs=getattr(args, "from_crs", None),
        central_meridian=args.central_meridian,
        false_easting=args.false_easting,
        false_northing=getattr(args, "false_northing", 0.0),
        decay_distance=args.decay_distance, clamp_margin=args.clamp_margin,
    )
    out_dir = Path(cfg.out_dir)
    result_count, control_count, outside_count = run_conversion(cfg)

    print(f"完成。输出目录: {out_dir.resolve()}")
    print(f"转换点数: {result_count}；控制点数: {control_count}")
    print(f"控制范围外点数: {outside_count}")
    print(f"中文结果: {(out_dir / '高程转换成果_中文.csv').resolve()}")
    print(f"CASS DAT: {(out_dir / '南方CASS_85高程.dat').resolve()}")
    print(f"Excel: {(out_dir / '输入点高差对比.xlsx').resolve()}")
    print(f"分析报告: {(out_dir / 'reliability_report.txt').resolve()}")
    print(f"Word报告: {(out_dir / '可靠性分析报告.docx').resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
