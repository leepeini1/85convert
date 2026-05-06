# h85convert — EGM2008 + 控制点平面拟合转 85 高程

将 GNSS 测量点的大地高/椭球高批量转换为中国 1985 国家高程基准（85 高程）。

核心思路：先通过 EGM2008 大地水准面模型计算高程异常 N，得到 EGM 初算高程 H_egm = h - N；再用已知 85 高程的控制点残差拟合平面改正模型，并对控制范围外的测点做外推衰减和限幅，最终输出可靠的 85 高程成果。

## 运行环境

只需要 Python 3.10+，**零依赖**（pyproj 可选）。

图形界面使用 Python 自带的 tkinter（Windows/macOS 官方 Python 已包含；Linux 需安装 `python3-tk`）。

## 安装

```bash
pip install .            # 从项目目录安装
pip install ".[pyproj]"  # 含可选 pyproj 依赖（支持 --from-crs）
```

安装后可直接在终端使用：

```bash
h85convert --points points.csv --controls controls.csv --egm egm_grid.csv --out-dir output
h85convert-gui   # 启动图形界面
```

也可以不安装，直接从项目目录运行：

```bash
python3 run_cli.py --points points.csv --controls controls.csv --egm egm_grid.csv
python3 run_gui.py
```

## 快速开始

### 最简用法（点文件已含 N_egm 列）

```bash
python3 -m h85convert.cli --points points.csv --controls controls.csv --out-dir output
```

### 使用 EGM 格网 CSV

```bash
python3 -m h85convert.cli \
  --points points.csv \
  --controls controls.csv \
  --egm egm_grid.csv \
  --out-dir output
```

### 使用 GeographicLib PGM 模型 + CGCS2000 高斯 3 度带

```bash
python3 -m h85convert.cli \
  --points points.csv \
  --controls controls.csv \
  --pgm egm2008-1.pgm \
  --coord-type cgcs2000-gauss3 \
  --central-meridian 108 \
  --out-dir output
```

### 使用 PGM 模型 + 经纬度输入

```bash
python3 -m h85convert.cli \
  --points points_lonlat.csv \
  --controls controls_lonlat.csv \
  --pgm egm2008-1.pgm \
  --coord-type lonlat \
  --out-dir output
```

### 使用 PGM + 其他投影坐标（需要 pyproj）

```bash
python3 -m pip install pyproj
python3 -m h85convert.cli \
  --points points.csv \
  --controls controls.csv \
  --pgm egm2008-1.pgm \
  --coord-type xy \
  --from-crs EPSG:4547 \
  --out-dir output
```

## 输入文件格式

支持 CSV、DAT、TXT 和 XLSX，逗号/空格/制表符分隔均可，编码自动检测（UTF-8 / GBK / CP936）。

### 测量点文件

**推荐带表头：**

```csv
id,x,y,h,N_egm
P1,592036.2358,2960949.9927,396.8800,28.123
P2,592036.0545,2960945.6108,395.2700,28.124
```

| 列 | 含义 | 必需 |
|----|------|------|
| id | 点号/点名 | 否，缺省自动编号 |
| x | X 坐标或经度 | 是 |
| y | Y 坐标或纬度 | 是 |
| h | 大地高/椭球高 | 是 |
| N_egm | EGM 高程异常 | 否（无则需提供 --egm 或 --pgm） |

**无表头兼容格式（南方/CASS DAT）：**

```
id,,x,y,h
```

### 控制点文件

**推荐带表头：**

```csv
id,x,y,h,H85,N_egm
K1,592000,2960000,390.123,361.950,28.100
K2,593000,2960000,389.888,361.730,28.110
K3,592000,2961000,391.020,362.860,28.090
K4,593000,2961000,390.600,362.430,28.120
```

| 列 | 含义 | 必需 |
|----|------|------|
| H85 | 已知 85 高程 | 是 |
| N_egm | EGM 高程异常 | 否 |

### EGM 格网文件（--egm）

```csv
x,y,N_egm
592000,2960000,28.100
593000,2960000,28.110
```

也支持 `lon,lat,N` 格式——注意坐标类型必须和测量点/控制点一致。

### PGM 模型文件（--pgm）

支持 GeographicLib 格式的 EGM2008 PGM 模型，如：
- `egm2008-1.pgm`（1 弧分，~467 MB，推荐）
- `egm2008-5.pgm`（5 弧分，~75 MB）

> 软件已针对大 PGM 文件做了内存优化：1 弧分网格无需额外依赖即可在 1 GB 内存机器上运行。

## CLI 参数速查

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `--points` | 必填 | 测量点文件路径 |
| `--controls` | 必填 | 控制点文件路径 |
| `--egm` | 无 | EGM 格网 CSV |
| `--pgm` | 无 | PGM 模型文件（和 --egm 二选一） |
| `--coord-type` | `xy` | `xy` / `lonlat` / `cgcs2000-gauss3` |
| `--central-meridian` | 无 | 中央经线（度），如 108 |
| `--false-easting` | 500000 | 假东（m），坐标已去假东则填 0 |
| `--false-northing` | 0 | 假北（m） |
| `--from-crs` | 无 | EPSG/PROJ CRS，需 pyproj |
| `--out-dir` | `h85_output` | 输出目录 |
| `--decay-distance` | 自动 | 凸包外衰减距离（坐标单位） |
| `--clamp-margin` | 0.03 | 改正数限幅余量（m），-1=不限幅 |

## 图形界面

```bash
python3 run_gui.py
# 或安装后：
h85convert-gui
```

GUI 提供：
- 文件选择对话框
- 手工输入控制点（可从 Excel 粘贴）
- 坐标/参数下拉配置
- 实时进度条
- 一键打开 Word 可靠性报告

详见 `Windows图形界面使用说明.md`。

## 输出文件

转换完成后在输出目录生成：

| 文件 | 内容 |
|------|------|
| `高程转换成果_中文.csv` | 每个测点的完整转换结果（点号、坐标、原始高、N、改正数、85 高程、可靠性等级） |
| `输入点高差对比.xlsx` | Excel 版高差对比表 |
| `南方CASS_85高程.dat` | 南方 CASS 格式 DAT，可直接导入 |
| `高程转换成果.xlsx` | 综合 Excel（含成果、残差、留一检核、模型诊断） |
| `控制点残差_中文.csv` | 控制点残差与内符合精度 |
| `留一检核_中文.csv` | 留一交叉验证结果 |
| `可靠性分析报告.docx` | Word 报告，开头直接给出 **可采用 / 谨慎采用 / 不建议直接采用** 结论 |
| `reliability_report.txt` | 纯文本可靠性报告 |
| `converted_points.csv` | 英文机器可读成果，保留用于脚本处理 |
| `control_residuals.csv` | 英文控制点残差 |
| `loo_check.csv` | 英文留一检核 |
| `model_diagnostics.json` | 平面参数、RMSE、凸包面积等诊断数据 |

## 计算公式

```
H85 = h - N_EGM + correction_final
```

其中：

```
correction_plane = a·x + b·y + c        （控制点残差平面拟合）
residual = H85_known - (h - N_EGM)      （控制点残差）
```

**凸包内：** `correction_final = correction_plane`

**凸包外（外推衰减）：**
```
w = exp(-d / D)                          （d = 测点到凸包距离，D = 衰减距离）
correction_blended = w·correction_plane + (1-w)·mean(residual)
```

**限幅：** `correction_final ∈ [min(residual)-M, max(residual)+M]`（M = 限幅余量，默认 0.03 m）

## 可靠性等级

| 等级 | 条件 |
|------|------|
| 较高 | 凸包内且未触发限幅 |
| 中 | 凸包内但触发限幅，或凸包外近距离 |
| 较低 | 凸包外中距离 |
| 低 | 凸包外远距离 |

Word 报告会综合控制点 RMSE、残差极差、留一检核、几何分布等多项指标给出最终结论。

## 运行测试

```bash
python3 -m unittest discover -v tests/
```

## 示例

`examples/` 目录包含示例数据：

```bash
# 使用示例数据 + EGM CSV
python3 -m h85convert.cli \
  --points examples/points.csv \
  --controls examples/controls.csv \
  --egm examples/tiny_geoid.pgm \
  --out-dir examples/output
```
