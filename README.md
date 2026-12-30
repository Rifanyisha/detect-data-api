# detect-data-api

GC-MS 检测数据解析 API。开发顺序：

| 阶段 | 内容 | 对应包 | 状态 |
|---|---|---|---|
| 1 | 原始数据读取接口 + 统一中间模型 | `readers/`（base, registry）、`models/` | ✅ 已完成接口与模型 |
| 2 | ANDI/AIA CDF 读取器实现 | `readers/cdf_aia.py` | ✅ 已完成（CdfAiaReader，SN06/08/11 实测通过） |
| 3 | 信号处理与寻峰积分 | `processing/` | ✅ 已完成（SG 平滑 + find_peaks + 梯形积分） |
| 4 | 结果组装与校验 | `assembly/` | ✅ 已完成（AnalysisResult + assemble_result） |
| 5 | FastAPI 封装 | `api/` | ✅ 已完成（/api/v1/analyze 全链路） |

## 目录结构

```
detect-data-api/
├── pyproject.toml
├── .gitignore
├── docs/                         步骤图等文档
├── raw datas/                    原始数据（体积大，已在 .gitignore 中排除）
│   └── MTBLS866/                 10 个 ANDI/AIA .CDF + urls.txt + manifest.json
├── tools/                        第三方工具（aria2），不入库
├── src/detect_api/
│   ├── core/
│   │   └── exceptions.py         DetectApiError / ReaderError / SourceFileNotFoundError ...
│   ├── models/                   统一中间模型（第 1 阶段）
│   │   ├── base.py               DetectModel（arbitrary_types_allowed + extra=forbid）
│   │   ├── arrays.py             FloatArray / IntArray（numpy 一维数组列类型）
│   │   ├── common.py             Polarity / ChromatogramKind / DataFormat / SCHEMA_VERSION
│   │   ├── metadata.py           InstrumentInfo / AcquisitionInfo / RunMetadata
│   │   ├── chromatogram.py       Chromatogram（TIC / EIC）
│   │   ├── scans.py              ScanTable（每次扫描的摘要，列式数组）
│   │   ├── signals.py            SignalTable（点级 m/z 与强度，列式数组）
│   │   ├── signal.py             SignalData / SignalMetadata（通用一维信号：x/y + 采样率/单位/检测器）
│   │   ├── peaks.py              Peak / PeakTable（第 3 阶段填充）
│   │   └── sample.py             ParsedSample（顶层对象）
│   ├── readers/                  原始数据读取（第 1、2 阶段）
│   │   ├── base.py               RawDataReader 抽象基类
│   │   ├── registry.py           register_reader / resolve_reader 格式路由
│   │   ├── cdf_aia.py            CdfAiaReader：ANDI/AIA NetCDF (.cdf) 读取器
│   │   └── __init__.py           read_sample / read_sample_metadata 路由入口（导入即注册）
│   ├── processing/               第 3 阶段：寻峰积分
│   │   ├── config.py             PeakPickingConfig（平滑/阈值/间距/显著度/积分参数）
│   │   └── peak_picking.py       pick_peaks：SignalData -> PeakTable
│   ├── assembly/                 第 4 阶段：结果组装与校验
│   │   ├── result.py             AnalysisResult / SourceFileSummary / AlgorithmInfo / ResultSummary
│   │   └── assemble.py           assemble_result / summarize_source_file
│   ├── api/                      第 5 阶段：FastAPI 封装
│   │   ├── app.py                create_app / app + 领域异常 -> HTTP 状态码映射
│   │   ├── routes.py             GET /（中文网页）、GET /health、POST /api/v1/analyze（上传、大小限制、config 校验、include_signal）
│   │   ├── service.py            analyze_file：解析 -> SignalData(TIC) -> 寻峰 -> 组装
│   │   └── static/index.html     中文单页界面：上传、峰图（Canvas）、峰表、CSV/PNG/JSON 导出
│   └── db/                       （后续）MySQL 持久化
└── tests/
    ├── test_models.py            中间模型校验测试
    └── test_readers.py           读取器接口与路由测试
```

## 统一中间模型约定

- 顶层对象是 `ParsedSample`：`metadata` + `scans` + `signals` + `chromatograms` + `peaks`（第 3 阶段前为 `None`）+ `warnings`。
- 单位：带 `_s` 后缀的字段一律为**秒**；`m/z` 为 Th；强度为仪器原始单位。`ScanTable.retention_time_min` 提供分钟派生数组。
- 大数组用列式 numpy 数组存储（`FloatArray` 存 float64，`IntArray` 存 int64），不逐点建对象；序列化为 JSON 时自动转成 list。
- 第 i 个扫描的谱图 = `signals.mass_values[point_start[i] : point_start[i] + point_count[i]]`，可直接用 `ParsedSample.get_spectrum(i)`。
- 一致性由模型校验保证：数组等长、保留时间单调、`point_count` 之和等于数据点数、`metadata.scan_count/point_count` 与表一致。
- 模型 `extra="forbid"`，字段变更会直接暴露，避免静默丢数据。
- `SignalData`（`models/signal.py`）：通用一维信号 = `metadata`（`sampling_rate_hz` / `x_unit` / `y_unit` / `detector_type`）+ `x_values` / `y_values`（numpy 数组或 list 均可输入）。`Peak` 的 `start` / `end` / `apex` 与对应 `SignalData` 的 x 轴同单位，另含 `height` 峰高、`area` 积分面积，以及可选的 `snr` / `mz` / `label`。两者在 FastAPI 响应中可直接返回，数组自动序列化为 JSON 数组。

## 以 20150914-SN02.CDF 为基准的字段来源

| 中间模型字段 | AIA 来源 | SN02 实测值 |
|---|---|---|
| `scans.scan_number` | `actual_scan_number` | 0–5207 |
| `scans.retention_time_s` | `scan_acquisition_time` | 377.2–2331.5 s（6.29–38.86 min） |
| `scans.total_intensity` | `total_intensity` | 已验证 5208 个扫描全部等于该扫描强度之和 |
| `scans.point_start` / `point_count` | `scan_index` / `point_count` | 64–474 点/扫描，合计 915,601 |
| `signals.mass_values` | `mass_values`（float32，记录变量交错存放） | 50.10–599.50 |
| `signals.intensity_values` | `intensity_values`（float32） | 50 – 2.8e6 |
| `metadata.acquisition.*` | 全局属性 `experiment_type` / `external_file_ref_0` / `test_ionization_*` 等 | Centroided Mass Spectrum / MS50_600_Gradient7 / Electron Impact / + |
| `metadata.acquired_at` | `experiment_date_time_stamp` | 2015-09-15 02:59:00+02:00 |
| `metadata.raw_attributes` | 全部全局属性（无损保留） | 24 项 |

不进入中间模型的 AIA 字段（均为 SN02 实测不可用）：`mass_range_min`（恒为 0）、`mass_range_max`（仅在部分扫描有效）、`time_range_min/max`（恒为 -9999）、`time_values`（全为填充值 ~9.97e36）、`resolution`/`scan_duration`/`inter_scan_time`/`a_d_sampling_rate`（恒为 -9999）。

## 寻峰积分（第 3 阶段）

```python
from detect_api.processing import PeakPickingConfig, pick_peaks

cfg = PeakPickingConfig(
    sg_window_length=11,      # Savitzky-Golay 窗口（奇数点数）
    sg_polyorder=3,           # 多项式阶数
    min_height=1e5,           # 峰高阈值（y 单位），None 不限制
    min_prominence=2e5,       # 显著度阈值（y 单位），None 不限制
    min_distance_x=0.3,       # 相邻峰顶最小间距（x 轴单位，如秒），None 不限制
    integration_signal="smoothed",  # 或 "raw"：用平滑后/原始信号算峰高与面积
    clip_below_baseline=True,
)
table = pick_peaks(signal_data, cfg, signal_name="TIC")   # signal_data: SignalData
```

流程：Savitzky-Golay 平滑 → `scipy.signal.find_peaks(height, prominence, distance)` 寻峰 →
每个峰在“与相邻峰顶的中点”范围内取平滑曲线最低点为左/右基线点 → 连接左右基线点成直线基线 →
对 `信号 - 基线` 在 [左基线点, 右基线点] 上用 `np.trapezoid` 积分得峰面积；峰顶处基线校正后的高度为峰高。
结果 `PeakTable.method = "savgol_find_peaks_v1"`，`parameters` 保存参数快照。平直信号与浮点级伪峰会被自动剔除。

## 结果组装（第 4 阶段）

```python
from detect_api.assembly import assemble_result

result = assemble_result(
    signal,                  # SignalData：被分析的信号
    table,                   # PeakTable（pick_peaks 返回值）或 list[Peak]
    source="raw datas/MTBLS866/20150914-SN02.CDF",  # 路径现场算大小+SHA-256；也可传 RunMetadata / SourceFileSummary
    # 传入 PeakTable 时 algorithm_name / parameters / signal_name 默认沿用其 method / parameters / chromatogram
)
result.model_dump_json()     # 可直接作为 FastAPI 响应
```

`AnalysisResult` 字段：`schema_version`、`generated_at`、`source`（原始文件摘要：file_name / file_format / file_size_bytes / sha256 / acquired_at / sample_name / method_name）、`signal_name`、`algorithm`（name / version / parameters 快照）、`signal`（SignalData）、`peaks`（按 apex 升序、peak_id 连续 0..n-1）、`summary`（自动计算的 peak_count / total_area / max_height）。
模型自动校验：peak_id 连续、apex 升序、峰积分区间不超出信号 x 轴范围。

## API（第 5 阶段）

```bash
pip install -e ".[api]"
uvicorn detect_api.api.app:app --host 0.0.0.0 --port 8000
# Swagger 文档：http://127.0.0.1:8000/docs
```

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | 中文网页界面（单页 HTML，面向实验员）：上传 .CDF → 峰表 / TIC 峰图 / 导出 CSV / 下载 PNG / 下载 JSON |
| GET | `/health` | 健康检查，返回 `{"status": "ok"}` |
| POST | `/api/v1/analyze` | multipart 上传 `file`（必填）+ `config`（可选，寻峰参数 JSON 字符串）；查询参数 `include_signal`（默认 true）控制是否返回完整信号数组；返回 `AnalysisResult` JSON |

```bash
curl -F "file=@raw datas/MTBLS866/20150914-SN06.CDF" \
     -F 'config={"min_height":100000,"min_prominence":200000,"min_distance_x":0.3}' \
     http://127.0.0.1:8000/api/v1/analyze

# 只要峰表与摘要：include_signal=false，signal 只保留 metadata（响应约 4 KB，完整约 108 KB）
curl -F "file=@raw datas/MTBLS866/20150914-SN06.CDF" \
     "http://127.0.0.1:8000/api/v1/analyze?include_signal=false"
```

- 中文网页界面（`GET /`）：实验员打开浏览器即可用，无需编程知识——选择或拖入 `.CDF` 文件 → 参数表单（中文标签，全部有默认值，一般不用改）→ 点“开始分析” → 显示检出峰数、总峰面积、最高峰高、TIC 色谱图（红色阴影/圆点标出检出峰）、峰表（含秒与分钟两种保留时间）→ 一键“导出峰表 CSV（Excel 可直接打开）”“下载峰图 PNG”“下载完整 JSON”。
- 上传文件只在临时目录中处理，请求结束即清理；大小上限默认 100 MB（环境变量 `DETECT_API_MAX_UPLOAD_BYTES` 可调）。
- 错误响应统一为 `{"detail": ..., "error_code": ...}`：415 `unsupported_format`、422 `corrupted_file`、413 文件过大、404 `source_file_not_found`、422 config 校验失败（含 `errors` 列表）。

## 快速开始

```bash
pip install -e ".[dev]"          # 或直接 python -m pytest（pyproject 已配置 pythonpath=src）
python -m pytest -q
```
