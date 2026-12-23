# Changelog

本文件记录 NPUSim（npusim / cannsim）的各版本变化、兼容性与弃用事项。

## Unreleased

### 新增

- `npusim record` 新增仿真超时自动停止：`--timeout` 指定最大仿真时长（纯数字为秒，或带 `s`（秒）后缀，如 `30s`；`0` 不限制，默认关闭），超时后自动终止整个仿真进程组（SIGTERM → 5s 宽限 → SIGKILL）并归档已产出的部分产物；亦可通过环境变量 `NPUSIM_TIMEOUT` 设定，CLI 优先。超时按普通失败退出（退出码 `1`），终端 Summary 与 `npusim.log` 会以 TIMEOUT 标注明确提示超时原因。经典 record 模式与 ktest 模式（`record -c`）均支持。
- 基础性能报告重新包含 SIMT warp occupancy（`SIMTWarpOccupancy`，经 `AsmMetrics.WarpOccupancy` 暴露）与每核 warp utilization 事件。两者由录制的 SIMT 指令时序和 `ExtendParams` 中的 `warp_id` / `exec_mask` 计算，不再要求 `--object-file` 或设备 ELF。
- `Low Warp Occupancy` 提示恢复：对已映射到汇编的 `VF_SIMT` 指令，warp occupancy 低于 50% 时给出提示。

### 变更

- 指令 trace 事件的 `args` 不再输出空的 `arguments` 字段（原取自 `ExecInstrParams`），其余字段不变。解析 trace JSON 的外部脚本如依赖该键需相应调整。
- `AsmMetrics` / `SourceLineMetrics` 视图移除以下列：`InstrParams`、`LiveGPRegisters`、`LiveSharedRegisters`、`VfSimtTidX`、`VfSimtTidY`、`VfSimtTidZ`、`VfSimtRegNum`。直接查询这些列的脚本需改用其它列，或自行从 `ExecutedInstructions` / `SourceInstructions` 取值。

### 移除

- 移除在当前采集契约下无法产出结果的遗留分析器：`RegionTracingAnalyzer`、`Ascend950SIMTRegionTracingAnalyzer`、`Ascend950SIMDRegionTracingAnalyzer`、`LiveRegistersAnalyzer`、`Ascend950LiveRegistersAnalyzer`、`Ascend950VfSimtAnalyzer`，并从 `AnalyzerManager` 取消注册。这些分析器依赖录制已不再填充的 `ExecInstrParams` 文本或 `VfSimtInvocations` 表，在现有录制上只会得到空结果。
- 随之删除 `LiveRegisters`、`VfSimtInvocations` 表。`Regions` / `RegionNames` 表结构保留：trace 前端在表为空时自动跳过，无 region 数据时只是不产生 region 事件。
