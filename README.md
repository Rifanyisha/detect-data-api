# detect-data-api

GC-MS 检测数据解析 API。开发顺序：

| 阶段 | 内容 | 对应包 | 状态 |
|---|---|---|---|
| 1 | 原始数据读取接口 + 统一中间模型 | `readers/`（base, registry）、`models/` | ✅ 已完成接口与模型 |
| 2 | ANDI/AIA CDF 读取器实现 | `readers/cdf_aia.py` | 待做 |
| 3 | 信号处理与寻峰积分 | `processing/` | 待做 |
| 4 | 结果组装与校验 | `assembly/` | 待做 |
| 5 | FastAPI 封装 | `api/` | 待做 |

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
│   │   └── cdf_aia.py            （第 2 阶段）CdfAiaReader
│   ├── processing/               （第 3 阶段）基线校正 / 平滑 / 寻峰 / 积分 / 信噪比
│   ├── assembly/                 （第 4 阶段）结果组装与校验
│   ├── api/                      （第 5 阶段）FastAPI 路由、上传、任务、错误码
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

## 快速开始

```bash
pip install -e ".[dev]"          # 或直接 python -m pytest（pyproject 已配置 pythonpath=src）
python -m pytest -q
```
