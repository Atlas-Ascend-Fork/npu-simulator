# 使用指南

NPUSim 支持两种模式的操作：
- **record** 模式，通过仿真模型运行目标应用程序，并采集仿真过程中的数据。
- **report** 模式，后处理已采集的仿真数据生成仿真视图供操作员进行性能分析使用。

命令详细说明可以使用如下命令进行查看。

```bash
npusim --help
```
---

## 默认采集与分析选项

`record` 和 `report` 支持 `--feature-list`，用逗号分隔可选分析名称。默认值为：

```text
scalar-ipc,vec-ipc,simd-perf,simd-sampling,memory-utilization,roofline,sol,bubble,call-stack
```

录制时根据功能依赖自动设置 `CANNSIM_COLLECT`。以上默认功能需要
`instr,mem,ub,ccu,pmu,simd,simt,spr,icache,ddr`。其中 `sol` 需要 `ddr` 来分析 DDR 吞吐率，
`call-stack` 复用基础指令数据，无需额外的采集类别。显式设置的 `CANNSIM_COLLECT` 始终原样传递，包括空值。

```bash
# 默认功能，录制后自动生成报告。
npusim record /path/to/app -s Ascend950 -n 0 -g

# 只启用 scalar IPC 与 Roofline 及基础分析，自动采集 instr,ub,ccu,simt,spr。
npusim record /path/to/app -s Ascend950 -n 0 -g --feature-list scalar-ipc,roofline

# 仅基础报告（包含可用的 Source/Assembly 数据），自动采集 instr,ccu,simt,spr。
npusim record /path/to/app -s Ascend950 -n 0 -g --feature-list ''

# 对已有记录只启用 Roofline；不会补采录制时缺失的数据。
npusim report -e /path/to/recording -n 0 --feature-list roofline
```

显式功能列表替换默认列表；未知功能名会在执行前报错。未指定功能列表时，
显式 `BIPROF_OPTS` 仍替换整个默认功能集，包括 `BIPROF_OPTS=''`。
显式 CLI 功能列表优先于环境中的功能开关，日志级别等其他后端设置仍保留。
多卡报告的隐式默认功能不包含 scalar/vector IPC。
录制时仍需 `-g` 才会自动生成报告，`-g vf` 保留为显式 VF JSON 导出请求。

基础分析采集 `instr,ccu,simt,spr`，支持原有的 SIMT GM 地址指标和 SPR 指令属性。
默认分析包含 `vec-ipc`、`memory-utilization`、`roofline`、`sol`、`simd-perf` 和 `bubble`。
`bubble` 的 cache-miss 分类需要 `icache` 采集。`smart-pipes`、`critical-path`
和 `vf-report-json` 均不默认启用；VF JSON 需通过 `-g vf` 或功能列表显式请求。
基础 `ccu` 数据仍用于队列利用率、dispatch 和同步等待信息。
仅使用原有 BiProf 分析选项，没有新增 SIMT、SPR 或 ICache 独立分析开关。
各项分析仍依赖实际输入，纯 SIMT kernel 可能没有 SIMD PMU、SIMD sampling
或本地内存访问事件。
完整依赖、额外明细及覆盖规则见[功能与采集依赖表](../../../npusim/prof/docs/command_line_features.md)。

## 数据采集（record 模式）

基于仿真运行目标程序，采集数据，目标程序可以是可执行文件、shell 脚本、python 脚本等。

> **注意**：以本地文件形式传脚本时（如 `npusim record ./run.sh`），脚本需带执行位且首行带
> `#!`（如 `#!/usr/bin/env python3`）。未加执行位或无 shebang 的 python 脚本请改用命令模式：
> `npusim record "python3 train.py"`。

**命令格式**：
- npusim record [options] {user_app}

**命令参数**

|参数|可选/必选|说明|
| --- | --- | --- |
|--feature-list | 可选 | 逗号分隔的可选分析功能；空字符串仅保留基础分析。|
|--soc-version 或 -s | 必选 | 指定模拟目标芯片版本（如：Ascend950）。ktest 模式（-c）下不可指定。|
|--output 或 -o | 可选 | 生成文件所在路径，可配置为绝对路径或者相对路径，并且执行工具的用户需要具有读写权限。如果未指定路径，则默认在当前目录下保存数据。|
|--gen-report 或 -g | 可选 | 仿真成功后自动生成分析报告，默认不自动生成。普通 `-g` 按默认功能列表生成报告（不含 `vf-report-json`）；使用 `-g vf` 或在 `--feature-list` 中显式指定 `vf-report-json` 可导出 VF JSON。|
|--user-option 或 -u | 可选 | 用户自定义算子参数，以命令行选项形式传递给算子程序。ktest 模式（-c）下不生效，指定时工具会打印告警。|
|--core-id 或 -n | 可选 | 仿真期间启用日志的 AI Core，格式同 report -n：`all`（全核，信息完整但日志量大）、`0-2,12-14`（指定核区间，聚焦关键核兼顾覆盖与效率）、`5`（单核，日志最小分析最快但无法发现跨核问题）。默认仅 core 0（不注入 `CORE_ENABLE_MASK`，沿用模型默认）；配合 -g 且未指定时自动报告同样使用 core 0。|
|--case-dir 或 -c | 可选 | ktest 模式：指定用例目录，工具以 `camodel ./sim` 方式运行仿真，并将该目录软链接为 `case`（用例目录需含 top.json，用于探测芯片数量）。指定后 user_app 与 -s/--soc-version 不可同时使用；--chip 与 -u 不生效（拓扑由 top.json 决定），指定时工具会打印告警；-n 生效（写入 CORE_ENABLE_MASK）。|
|--sim_mode | 可选 | 指定仿真模式：`ca`（精确时序仿真，默认）或 `pv`（程序员视图仿真：仅做功能仿真，速度更快，不包含精确时序信息，适合功能验证场景）。|
|--chip | 可选 | 通信域内仿真卡数，设置 `CAMODEL_SIM_RANK_SIZE`；>1 时自动启用多卡通信仿真栈（不指定则读 `CAMODEL_SIM_RANK_SIZE`，默认 1）。ktest 模式（-c）下不生效，拓扑由用例 top.json 决定。|
|--timeout | 可选 | 最大仿真时长（单位：秒），超时后自动终止仿真进程组并归档已产出的部分产物。接受纯数字（如 `90`）或带 `s` 后缀的值（如 `30s`）；`0` 表示不限制（默认）。未指定时读取环境变量 `NPUSIM_TIMEOUT`，命令行显式传入的值优先。仿真超时时按普通失败退出（退出码 `1`），终端 Summary 与 `npusim.log` 会以 TIMEOUT 标注明确提示超时原因。|
|user_app|必选|待运行的算子程序或命令（如 `./app`、`"python train.py"`、`"bash run.sh"`）。命令中含空格时，需将整条命令用引号括成一个参数；命令模式支持 `&&`、管道、重定向等 shell 语法，整条命令原样交给 shell 执行。ktest 模式（-c）下不可指定。|

命令详细说明可以使用如下命令进行查看。

```bash
npusim record --help
```

**使用示例**
1. 完成算子开发和编译。
2. 执行仿真命令，可参考以下使用示例。

    ```bash
    # 方式一（推荐）：启用仿真采集并自动生成报告，用于后续性能分析
    $ npusim record /path/to/app -o ./output -s Ascend950 --gen-report

    # 方式二：仅仿真采集，不生成报告（如后续需手动执行 npusim report 再生成）
    $ npusim record /path/to/app -o ./output -s Ascend950
    ```

    如需限制最大仿真时长（如防止挂死占用机器），可在任一方式上追加 `--timeout` 参数（单位为秒），例如 `--timeout 7200`。

3. 命令完成后，会在默认路径或指定的“output”目录下生成以“`npusim_{timestamp}_${user_app}`”命名的文件夹，结构示例如下：

    ```text
    npusim_{timestamp}_{user_app}
    ├── npusim.log                         # 仿真主日志（含精度对比结果）
    └── record/                            # 录制产物目录
        ├── *.db                           # cannsim_helper SQLite DB（report 阶段数据源）
        ├── chip{N}/                        # 多卡场景（--chip > 1 或 ktest）：每卡一个子目录
        │   └── *.db                       # 各卡的 cannsim_helper SQLite DB
        └── cannsim_helper.log             # cannsim_helper 库运行日志（诊断用）
    ```

    | 产物 | 说明 |
    | --- | --- |
    | `npusim.log` | 仿真主日志，包含启动参数、执行阶段记录、算子精度对比结果及告警信息。 |
    | `record/*.db` | cannsim_helper 生成的 SQLite 数据库，包含指令计数、IPC、存储利用率等结构化数据。 |
    | `record/chip{N}/*.db` | 多卡场景（`--chip > 1` 或 ktest 模式）下各卡独立的契约 DB；`npusim report` 会自动识别该布局并逐卡生成 `report/chip{N}_result/`。 |
    | `record/cannsim_helper.log` | cannsim_helper 动态库的运行日志，用于排查数据采集阶段的问题。 |

4. 用户可以获取算子执行结果，并进行精度的对比，结果展示在 `npusim.log`，示例如下。

    以下输出为 Ascend C 单算子直调精度比较结果实录，节选自本仓库 [tests/st/Samples/0_Introduction/matmul](../../../tests/st/Samples/0_Introduction/matmul/main.asc) 样例（复现命令：`npusim record -s Ascend950 ./matmul -u '256 256 256' -g`）的仿真日志；因算子与版本不同略有差异，请以实际输出为准。

    ```text
    max abs diff: 0.0
    point error count(>0.1): 0/65536
    ratio error count(>0.001): 0/65536, error ratio: 0.000000
    [PASS] NPU results are consistent with CPU.

    Parallel Simulation: All threads are joined.
    ```

5. 查看算子仿真结果，参考[数据分析（report模式）](#数据分析report模式)。

**退出码说明**

| 退出码 | 含义 |
| --- | --- |
| 0 | 仿真成功完成。 |
| 1 | 仿真失败（子进程非零退出，或参数 / 路径校验未通过）。仿真超时同样按此退出码退出，终端 Summary 与 `npusim.log` 会以 TIMEOUT 标注明确提示超时原因。 |
| 2 | 命令行参数格式错误（argparse 报错，含非法的 `--timeout` / `NPUSIM_TIMEOUT` 值）。 |

---

## 数据分析（report模式）

基于采集到的数据生成性能分析报告，如指令流水图、AI Core 利用率报告、性能分析汇总等。

> 说明：性能分析报告模块基于 Python 标准库实现，输出标准 Chrome Tracing JSON（指令流水图、AI Core 利用率）及结构化分析汇总（summary.json），无需安装第三方绘图库。指令流水图可直接使用 [Perfetto](https://ui.perfetto.dev) 或 Chrome 浏览器打开查看。

**命令格式：**
- npusim report [options]

**命令参数**

|参数 | 可选/必选 | 说明|
| --- | --- | --- |
|--feature-list | 可选 | 逗号分隔的可选分析功能；空字符串仅保留基础分析。|
|--export 或 -e | 必选 | 仿真执行结果目录，指定到`npusim_{timestamp}_${user_app}`层，可配置为绝对路径或者相对路径，且执行用户需具有读写权限。|
|--output 或 -o | 可选 | 性能分析报告（含指令流水图）输出目录，可配置为绝对路径或者相对路径，且执行用户需具有读写权限。若未指定路径，默认写入 export 目录下的 `report` 子目录，即 `<export>/report`。|
|--core-id 或 -n | 可选 | 指定生成指令流水的核 ID，支持格式：`all`（全核，信息完整但日志量大）、`0-2,12-14`（指定核区间，聚焦关键核兼顾覆盖与效率）、`5`（单核，日志最小分析最快但无法发现跨核问题）。不指定默认生成 0 核的指令流水。|

命令详细说明可以使用如下命令进行查看。

```bash
npusim report --help
```

**使用示例**
1. 参考仿真执行算子仿真，对比输出示例，确保对应的结果执行正确。
2. 执行仿真结果解析命令，可参考以下执行用例。

    ```bash
    # 生成性能分析报告到 <export>/report 目录（默认仅分析核0）
    npusim report -e /path/to/npusim_{timestamp}_${user_app}

    # 在指定目录下生成核0、核1、核11、核12的性能分析报告
    npusim report -e /path/to/npusim_{timestamp}_${user_app} -o /path/to/report -n '0-1, 11-12'
    ```

3. 命令执行完后，会在 output 指定的目录（未指定时默认为 `<export>/report`）下生成对应的流水文件，文件格式为 json 格式，完整产物目录结构示例如下（以 `<export>` 目录为根）：

    ```text
    npusim_{timestamp}_{user_app}
    ├── record/                                        # 录制产物（见 record 模式说明）
    ├── npusim.log                                     # 仿真主日志
    └── report/
        └── results/
            └── {launch_id}_{kernel_name}_reports/    # 按 kernel launch 分类，每个 kernel 一个目录（如 0000_vector_add_reports）
                ├── aicore_utilization.json            # AI Core 利用率（Chrome Tracing JSON）
                ├── summary.json                       # 性能分析汇总（结构化 JSON，面向 AI/工具消费）
                ├── {db_stem}.npu-rep                   # 该 kernel 的 .npu-rep 归档（DB 表 CSV + manifest.json + 报告 JSON）
                ├── core_0/                            # 按 core 分组的 per-core 报告
                │   └── trace_core0.json               # 指令流水图（Chrome Tracing JSON）
                ├── core_1/
                │   └── ...
                └── ...
    ```

    | 产物 | 说明 |
    | --- | --- |
    | `{launch_id}_{kernel_name}_reports/aicore_utilization.json` | AI Core 利用率报告，展示各子核心（AIC/AIV0/AIV1）的活跃区间与占用率。详见 [AI Core 利用率](#ai-core-利用率报告)。 |
    | `{launch_id}_{kernel_name}_reports/summary.json` | 性能分析汇总，归一化聚合内核耗时、各流水线利用率、瓶颈诊断等维度，纯 JSON 面向 AI/工具消费。详见 [性能分析汇总](#性能分析汇总)。 |
    | `{launch_id}_{kernel_name}_reports/{db_stem}.npu-rep` | 该 kernel 的 `.npu-rep` 归档文件（DB 表 CSV、manifest.json 及报告 JSON 的打包），供外部工具（如 UI）消费；报告 JSON 保留引擎原始文件名（如 `core_0_tracing_report_0.json`）。 |
    | `core_*/trace_core*.json` | 指令流水图（标准 Chrome Tracing JSON），以指令维度展示时序关系，可用 Perfetto 或 Chrome 打开。详见 [指令流水图](#指令流水图)。 |

    > 说明：默认安装使用 BiProfRunner 后端，报告目录名为 `{launch_id:04d}_{kernel_name}_reports`（如 `0000_vector_add_reports`）；当 BiProfRunner 不可用并回退到 prof_demo 后端时，目录名为 `kernel_{launch_id:04d}_{kernel_name}_reports`。


4. 仿真结果查看。
- 将 trace_core*.json 文件导入 Chrome 浏览器（在地址栏输入 `chrome://tracing`）或[Perfetto](https://ui.perfetto.dev)后，将会展示指令流水图，流水图说明详见[指令流水图](#指令流水图)章节。

### AI Core 利用率报告

**功能说明**

AI Core 利用率报告以事件形式记录 kernel 执行期间每个 AI Core 各子核心（AIC 矩阵计算核、AIV0/AIV1 向量核）的活跃区间与占用率。每个子核心对应一条事件记录，包含所属核号（pid）、子核心类型（tid/name）、活跃起始时间（ts，微秒）、活跃时长（dur，微秒）及占用率百分比（args.utilization）。占用率基于子核心首条指令到末条指令的时间跨度（而非指令耗时累加）占整个 kernel 执行窗口的比例计算。

通过对比各子核心的占用率数值与活跃时间区间，可评估子核心的利用充分程度与并行性：占用率接近 100% 且各子核心活跃区间高度重叠，说明计算与向量搬运充分并行；占用率明显偏低或活跃区间相互错开，则存在串行等待或空闲。

### 性能分析汇总

**功能说明**

性能分析汇总报告（summary.json）以结构化 JSON 格式聚合单次 kernel 仿真的关键性能指标，无需可视化工具即可直接解析，适合 AI/工具消费与批量自动化瓶颈分析。主要包含以下维度：

- `kernel_info`：内核基础信息，包括活跃 AI Core 数（ai_core_active）、总时钟周期（kernel_total_clocks）、主频（frequency_ghz）与执行指令数（kernel_instructions_executed），用于快速估算 kernel 规模与执行时长。
- `pipe_utilization`：各流水线（SCALAR/CUBE/MTE1/MTE2/FIXP 等）利用率统计，每条流水线给出 mean/max/min 及 per_core 逐核数值。
- `top_level_diagnosis`：瓶颈诊断结论，包括主导流水线（dominant_pipeline）、主导流水线利用率（dominant_pipeline_util）与流水线不均衡比（imbalance_ratio），可据此快速定位优化方向。
- `scalar_instructions`：按子核心类型（AIC/AIV）统计的标量指令计数，含总数（total_count）、load/store 计数（load_count/store_count）与读写比（load_store_ratio）。
- `aiv_vector_instructions`：向量指令统计，含 RVEC 系列指令计数（RVECEX/RVECLD/RVECST）与 UB 流量占比（ub_traffic_ratio）；kernel 含 SIMD/SIMT 向量执行时，还输出对应平均 IPC（如 SIMD_ScalarIPC、SIMD_ExecIPC、SIMT_ExecIPC、SIMT_BranchIPC 等）。
- `cache`：缓存指标，含 ICache refill 次数（icache_refill_count）与 refill 耗时（icache_refill_ticks，无 refill 时为 null）。
- `bandwidth`：各搬运路径（如 MTE2 OUT→L1、L1→L0A/L0B、FIXPIPE L0C→OUT）的带宽统计，每条路径含总带宽（total_gbps）、带宽利用率（bandwidth_utilization）、平均单次传输带宽（avg_transaction_gbps）与传输次数（transaction_count）；无流量的路径对应条目为 null。
- `pipeline_overlap`：计算与搬运流水线之间的重叠率，用于判断访存与计算是否充分并行：重叠率低说明搬运与计算交替执行，存在可优化的流水线空泡；仅统计两侧流水线均有活动的核；只有一侧活动的核不参与汇总。参与核上，将重叠时长之和除以两侧活动并集时长之和；无可统计活动时为 null。建议结合逐核利用率判断负载是否均衡。
- `simd_vf_metrics`：VF（向量函数）执行统计与 stall 指标，含 VF 执行次数、活跃核数、平均/最大/最小执行周期、exec IPC、stall 事件数/周期数与 stall 占比等。该字段始终存在，kernel 不含 VF 指令时为空对象 `{}`。

### 指令流水图

**功能说明**

指令流水图以指令维度展示时序关系，并关联调用栈快速定位瓶颈位置。

**使用说明**

trace_core*.json 文件为标准 Chrome Tracing JSON，建议优先使用 Perfetto 打开查看，也可通过 Chrome 浏览器打开。

- **Perfetto（推荐）**：Perfetto 是一款开源的 trace 可视化分析工具。访问 https://ui.perfetto.dev ，点击“Open trace file”将 trace_core*.json 导入即可。Perfetto 支持大文件加载、多泳道筛选与 SQL 查询，体验优于 Chrome 内置 tracing。浏览器对单页面的运行时内存限制通常约为 **2GB**（因浏览器、操作系统和架构而异），且 trace 加载后的运行时内存表示通常大于原始文件大小，文件过大时可能加载失败（参见 [Perfetto 大文件文档](https://perfetto.dev/docs/visualization/large-traces)）。打开后效果如下图所示。

![Perfetto打开指令流水图示例1](images/perfetto_tracing_1.png)
![Perfetto打开指令流水图示例2](images/perfetto_tracing_2.png)

- **Chrome 浏览器**：在地址栏输入“chrome://tracing”，并将指令流水图文件（trace_core*.json）拖到空白处打开，键盘上输入快捷键（W：放大，S：缩小，A：左移，D：右移）可进行查看。

关键字段说明如[**表 1**  关键字段说明](#关键字段说明)。

**表 1**  关键字段说明<a id="关键字段说明"></a>

|字段名|字段含义|
|---|---|
|Scalar|标量运算单元。|
|Vector|向量运算单元。|
|Cube|矩阵乘运算单元。|
|MTE1|数据搬运流水，数据搬运方向为：L1 ->{L0A/L0B, UBUF}。|
|MTE2|数据搬运流水，数据搬运方向为：{DDR/GM, L2} ->{L1, L0A/B, UBUF}。|
|MTE3|数据搬运流水，数据搬运方向为：UBUF -> {DDR/GM, L2, L1}、L1->{DDR/L2}。|
|FIXP|数据搬运流水，数据搬运方向为：FIXPIPE L0C -> OUT/L1。（仅支持该流水展示的公开目标支持展示）|
|FLOWCTRL|控制流指令。|
|CACHEMISS|未命中 ICache。|
|USEMASK|自定义打点范围。若同一个 USEMASK 内存在范围嵌套或只有 TRACE_START 无 TRACE_STOP 时，不能正常绘制指令流水图。|
|PUSHQ|VF/SMIT_VF 类指令。|
|RVECLP|vector 寄存器 LOOP 指令。|
|RVECSU|vector 寄存器 ASU 指令，包含跳转和标量数据处理。|
|RVECLD|vector 寄存器 LOAD 指令。|
|RVECEX|vector 寄存器 EXECUTE 指令。|
|RVECST|vector 寄存器 SET 指令。|

指令流水图中每个轨道（Perfetto/Chrome Tracing 中的泳道）的名称由“核心类型_流水线分组+区段_指令类型”组合而成，例如 `AIC_CUBEINSTR_CUBE` 表示 AIC 核 Cube 流水线的指令执行轨道。各轨道名含义见[**表 2**  轨道名说明](#轨道名说明)。

**表 2**  轨道名说明<a id="轨道名说明"></a>

|轨道名（模式）|含义|
|---|---|
|AIC / AIV0 / AIV1|核心类型前缀：矩阵计算核 / 向量核 0 / 向量核 1，轨道按子核心分组|
|INSTR / PRE / POST|区段后缀：指令执行区段 / 前置区段 / 后置区段|
|CUBE / SCALAR / SCALAR_LDST / MTE1 / MTE2 / MTE3 / FIXP / PUSHQ|主流水线指令执行轨道，指令含义见[表 1](#关键字段说明)；其中 `SCALAR_LDST` 为标量 load/store 指令单独拆出的轨道|
|RVECEX / RVECLP / RVECSU / RVECST / RVECLD|vector 寄存器各类指令执行轨道，含义见[表 1](#关键字段说明)|
|WARP00 / WARP01 ...|SIMT 模式下按 warp 划分的向量指令轨道，每个 warp 一条|
|*_DISPATCH|指令调度轨道，展示指令从派发到进入执行流水的时间|
|*_QUEUE_EVENTS|队列满停顿事件轨道，标记 `QUEUE FULL` 导致的阻塞|
|*_ICACHE_EVENTS|ICache 事件轨道，含 `ICACHE REFILL`/`ICACHE_HIT`/`ICACHE_MISS`|
|*_DCACHE_EVENTS|DCache 事件轨道，含 `DCACHE REFILL`/`DCACHE_HIT`/`DCACHE_MISS`|
|*_CUSTOM_TRACE|用户自定义打点（USEMASK）区间轨道|
|*_AUTO_TRACE|自动识别的代码区间打点轨道|
|*_UB_UTILIZATION / *_L1_UTILIZATION / *_L0A~L0C_UTILIZATION|UB/L1/L0A/L0B/L0C 各级存储利用率计数器轨道|
|*_UNIT_UTILIZATION|子核心单元利用率计数器轨道|
|*_ISSUE_QUEUE_UTILIZATION / *_EXEC_QUEUE_UTILIZATION|流水线派发队列 / 执行队列占用率计数器轨道|

---
