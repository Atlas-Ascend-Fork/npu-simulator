# record 模块

AscendC Kernel 仿真录制的核心编排层——将 CLI 参数解析、路径计算、子进程执行、产物归档、报告生成和终端展示拆分为独立职责的子模块，由 `record.py` 中的 `CannsimRecord` 按三阶段流水线串联。

## 目录结构

```
record/
├── __init__.py       # 公开入口：record(), RecordConfig
├── config.py         # RecordConfig 数据类 + CLI 参数归一化
├── paths.py          # Ascend 工具链 / CA Model / 输出目录路径解析
├── runtime.py        # 运行目录创建 + 子进程环境变量构建
├── launch_spec.py    # 用户应用输入归一化（LaunchSpec 数据类）
├── runner.py         # 子进程执行 + Dashboard 实时监控
├── artifacts.py      # 仿真产物归档 + 内部目录清理
├── auto_report.py    # 成功后自动触发报告生成
├── presentation.py   # 终端 UI：横幅、阶段标记、汇总块
├── record.py         # 主编排器（CannsimRecord 三阶段流水线）
```

## 模块流程图

```mermaid
flowchart TD
    api["__init__.py<br/>公开 record(), RecordConfig"] --> config["config.py<br/>RecordConfig / CLI 参数归一化"]
    api --> orchestrator["record.py<br/>CannsimRecord 主编排器"]
    config --> orchestrator

    orchestrator --> launch["launch_spec.py<br/>构建 LaunchSpec"]
    orchestrator --> stage1["Stage 1<br/>参数 / SoC / core 校验"]
    stage1 --> paths["paths.py<br/>解析 Toolkit / CA Model / 输出目录"]
    paths --> stage2["Stage 2<br/>创建 target_dir / record_dir"]
    stage2 --> runtime["runtime.py<br/>准备运行目录 / 子进程环境变量"]
    runtime --> runner["runner.py<br/>启动 USER_APP / Dashboard 监控"]
    runner --> artifacts["artifacts.py<br/>归档 instr.bin / log / run_log"]
    artifacts --> summary["presentation.py<br/>阶段输出 / 汇总展示"]

    orchestrator --> summary
    orchestrator --> auto_report["auto_report.py<br/>成功后可选生成 report"]
```

## 三阶段流水线

`CannsimRecord.run()` 顺序执行三个阶段，任一阶段失败即终止：

| 阶段 | 方法 | 职责 | 关键依赖 |
|------|------|------|----------|
| Stage 1 | `stage1_parameter_check` | 验证 `RecordConfig` 参数合法性；解析 core 列表与 SoC 版本 | `config`, `soc_info` |
| Stage 2 | `stage2_define_paths` | 解析 Ascend 工具链路径、CA Model 路径、创建输出目录 | `paths` |
| Stage 3 | `stage3_execute` | 写入 SoC 元数据 → 准备运行目录 → 构建环境 → 执行子进程 → 归档产物 | `runtime`, `runner`, `artifacts` |

## 子模块详情

### config — 录制配置

- **`RecordConfig`** — dataclass，持有 CLI 转译后的所有录制参数：
  `user_app`, `output`, `soc_version`, `gen_report`, `user_option`, `object_file`, `core_id`, `timeout`
  （`timed_out` 为 `record()` 结束后的回填状态，非输入参数）。
- **`parse_duration(raw)`** — 把超时时长归一化为秒：只接受秒，纯数字（如 `90`、`1.5`）或带 `s` 后缀（如 `30s`，大小写不敏感）；`0` 表示不限制；分钟/小时（`30m`、`2h`）、负数等其他写法抛 `ValueError`。
- **`resolve_timeout(cli_value, env)`** — 解析生效超时：显式 CLI 值 > `$NPUSIM_TIMEOUT` > 0（不限制）。
- **`build_record_config_from_args(args)`** — 从 argparse Namespace 构造 `RecordConfig`。
- **`normalize_gen_report(raw)`** — 归一化 `--gen-report` 参数（`True → "true"`，`False → ""`，`"vf"` → `"vf"`）。

### paths — 路径解析

- **`RecordPaths`** — frozen dataclass：`ascend_toolkit_path`, `ca_model_path`, `target_dir`, `record_dir`, `cannsim_log`。
- **`resolve_record_paths(output, soc_version, launch)`** — 读取 `ASCEND_TOOLKIT_HOME` 环境变量，构造 CA Model 路径，创建时间戳命名的 `target_dir` 与 `record_dir`。
- **`RecordPathError`** — 自定义异常，携带 `context` 字典用于诊断输出。

### runtime — 运行环境

- **`prepare_runtime_dirs(app_cwd, target_dir)`** — 在 `app_cwd` 下创建 `log/`, `log/ub_log/`, `run_log/`；在 `target_dir` 下创建 `record/log_ca/`。
- **`build_execution_env(...)`** — 构建子进程环境：向 `LD_LIBRARY_PATH` 注入 CA Model 路径，设置 `CORE_ENABLE_MASK`（十六进制掩码），`CAMODEL_LOG_PATH`，`STARS_LOG_PATH`；对 Python 启动设置 `TASK_QUEUE_ENABLE=0`。

### launch_spec — 启动规格

- **`LaunchSpec`** — frozen dataclass：`raw`, `kind`（binary / script / command），`label`, `argv`, `cwd`, `asset_roots`, `is_python`, `executable_path`。
- **`build_launch_spec(raw_user_app, user_option, cwd)`** — 判断用户输入是本地文件还是 shell 命令，自动检测 ELF / Python / Shell 脚本，生成结构化启动规格。

### runner — 子进程执行

- **`RunResult`** — dataclass：`success`, `dashboard`, `stderr_tail`, `interrupted`, `timed_out`, `returncode`。
- **`run_user_app_with_dashboard(argv, env, cwd, log_path, title, timeout=0.0)`** — 以 `start_new_session=True` 启动子进程；stdout/stderr 读线程同时写日志并喂给 Dashboard；`KeyboardInterrupt` 时终止进程组（SIGTERM → SIGKILL 逐级升级）。
- **超时保护** — `timeout > 0` 时主线程 `wait(timeout)` 到点即触发 `_terminate_process_group`（SIGTERM → 5s 宽限 → SIGKILL），`RunResult.timed_out` 回传；计时起点为子进程 Popen，仅覆盖仿真执行段。超时前后的配置 / 事件以 `[npusim]` 标记行写入 `npusim.log`，超时触发的终止即使退出码为 0 也判失败。

### artifacts — 产物归档

- **`archive_assets(record_dir, asset_names, asset_roots, on_fail_delete)`** — 将仿真产物从运行目录移至 `record_dir`；若 `record_dir` 不可用且 `on_fail_delete=True`，则删除残留产物。
- **AI Core object 自动归档** — 本地 ELF binary 启动且环境中存在 `msobjdump` 时，record 会将设备 ELF 提取到 `record/aicore_objects/`；提取失败只告警，不阻断仿真。Python、shell command 和非 ELF script 暂不提取。
- Plain `"/path/to/ELF --args"` invocations (including CSL) also use binary mode. Shell expressions, interpreter commands and scripts retain their existing launch mode.
- **`cleanup_internal_dirs(record_dir)`** — 收尾清理工具：从归档目录移除 `log/`, `log_ca/`, `run_log/`；主录制流程在 summary / auto-report 后自动调用。

### auto_report — 自动报告

- **`generate_auto_report(record_dir, target_dir, gen_report, core_id, object_file)`** — 在录制成功后调用 `report.generate_report`；当 `gen_report == "vf"` 时启用 `export_vf`。
- 未显式传入 `--object-file` 时，prof 按当前 kernel 的精确符号从 `aicore_objects/` 选择设备 ELF；支持一个 ELF 包含多个 kernel 和多个 ELF。缺失/歧义不误选，关闭该 kernel 的 object-dependent 分析。旧目录的 `.user-app` 仅作为提取设备 ELF 的来源，宿主 ARM ELF 不直接交给 prof。
- With recorded instruction encodings, selection verifies every executed PC/code pair against ELF disassembly. Runtime/debug names can identify an inlined helper instead of the entry symbol; when names differ, selection requires a unique object and executed global entry group (`_mix_aic`/`_mix_aiv` form one group). Missing/conflicting encodings, mismatched code and ambiguous candidates disable object-dependent analysis. Helper 128-bit SIMT word order and zero-padded 32-bit encodings are normalized before comparison.
- Recorded PCs are relative to the launched entry, which may be nonzero in a shared ELF. Selection verifies `record_pc + entry_pc`; object import translates the selected instructions, functions and basic blocks back to launch-relative addresses once. `KernelInfo.object_entry_pc` preserves the offset for ELF/DWARF queries. Recorded address fields are not rewritten.
- 提取有超时上限，失败/不完整产物不自动使用，不覆盖已有归档。复制 record 目录后不依赖原 app。此特性只提供 object 自动归档与分析入口，不新增 Roofline 算法；源码映射仍需 DWARF。当前 detection 的 PC 标识只包含 core、不包含 kernel launch，多 kernel 归档场景会告警跳过 detection 源码行标注（检测仍执行）；prof 的逐 kernel object 分析不受影响。

### presentation — 终端展示

- 横幅：`print_start_banner()`。
- 阶段标记：`print_stage_ok(idx, name, extra)` / `print_stage_fail(idx, reason, context)`。
- Stage 3 前置：`print_stage3_preamble(...)` — 参考基准表 + 启动规格摘要。
- 汇总：`print_record_summary(state, success)` — 状态行、产物位置、警告、失败日志尾部、下一步提示。
- 辅助：`fmt_accent()`, `now_local_str()`, `fmt_returncode()`。

## 使用方式

```python
from pathlib import Path

from npusim.core.record import record, RecordConfig

cfg = RecordConfig(
    user_app="./my_kernel",
    output=Path("./out"),
    soc_version="Ascend950",
    gen_report="true",
    user_option="",
    object_file="",
    core_id="0",
)

result = record(cfg)   # 运行三阶段流水线，打印终端 UI
```

## 设计要点

1. **职责分离** — 配置、路径、环境、执行、归档、报告、展示各自独立子模块；`record.py` 仅做编排。
2. **结构化数据传递** — 阶段间通过 `RecordConfig` / `RecordPaths` / `LaunchSpec` / `RunResult` 等 dataclass 传递；其中路径与启动规格使用 frozen dataclass 表达不可变结果。
3. **优雅中断** — `runner` 将 `KeyboardInterrupt` 转化为进程组终止；`CannsimRecord` 记录中断状态并在汇总中展示已捕获的进度。
4. **超时保护** — `--timeout` / `$NPUSIM_TIMEOUT` 设定最大仿真时长，主线程 `wait(timeout)` 单点判定，超时走与失败一致的 partial 归档路径，终端 Summary 与 `npusim.log` 以 TIMEOUT 标注提示超时原因。
5. **CI 友好** — 设置 `NPUSIM_NO_DELAY=1` 可跳过阶段间延迟，加速自动化场景；旧变量 `CANNSIM_NO_DELAY=1` 仍兼容。

## Feature selection and collection

`record --feature-list` selects optional analyses using comma-separated names.
Without an explicit selection, the default list is:

```text
scalar-ipc,vec-ipc,simd-perf,simd-sampling,memory-utilization,roofline,sol,bubble,call-stack
```

`record` and `ktest` derive `CANNSIM_COLLECT` from the selected features. The
list above requires `instr,mem,ub,ccu,pmu,simd,simt,spr,icache,ddr`. `all` is never selected automatically.
An explicit `CANNSIM_COLLECT` is preserved exactly, including an empty value.

```bash
# Default feature list; generate a report after recording.
npusim record ./app -s Ascend950 -n 0 -g

# Only Roofline and scalar IPC plus base data; collect instr,ub,ccu,simt,spr.
npusim record ./app -s Ascend950 -n 0 -g --feature-list scalar-ipc,roofline

# Base report, including available Source/Assembly; collect instr,ccu,simt,spr.
npusim record ./app -s Ascend950 -n 0 -g --feature-list ''

# Analyze previously collected inputs; cannot add missing collection data.
npusim report -e /path/to/recording -n 0 --feature-list roofline

# Select Speed of Light as the only optional analysis; collect instr,ccu,simt,spr,ddr.
npusim record ./app -s Ascend950 -g --feature-list sol
```

Without a CLI feature list, an explicit `BIPROF_OPTS` replaces the entire default
feature set. `BIPROF_OPTS=''` disables optional defaults. An explicit feature list
overrides environment feature flags while retaining other backend settings.
The `-g` / `-g vf` report trigger remains available. `critical-path` and
`vf-report-json` are not defaults; VF JSON requires an explicit request such as
`-g vf` or `--feature-list vec-ipc,vf-report-json`. Multi-chip implicit defaults
omit scalar/vector IPC.

Base collection includes `instr,ccu,simt,spr` for BiProf's existing base analyses,
including queue utilization and dispatch information. This `ccu` dependency is independent of optional critical-path.
The default optional features include `bubble`; its cache-miss classification
requires the `icache` collector. `smart-pipes` is explicit opt-in. The required
`vec-ipc`, `memory-utilization`, `roofline`, `sol` and `simd-perf` are all defaults.
Only existing BiProf analysis flags are used; `--feature-list` is the selection
interface and no separate SIMT, SPR or ICache analysis options are introduced.

See the [complete feature/category map](../../prof/docs/command_line_features.md)
for input tables, additional trace details requiring explicit collection,
selection priority and kernel-specific missing-data behavior.
