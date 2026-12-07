# 典型案例

本章描述的案例都来源于 [CANN Samples](https://gitcode.com/cann/cann-samples) 仓库，可以先参考[环境安装](../quick_start/quick_install.md)章节安装对应的运行环境并下载样例代码。

```bash
git clone https://gitcode.com/cann/cann-samples.git
```

如需基于 `Samples/0_Introduction/matmul` 观察 `SET_FLAG` / `WAIT_FLAG`、`GET_BUF` / `RLS_BUF`，可参考[基于 Matmul 样例观察同步与 Buffer 依赖](./matmul_sync_buffer.md)。

如需基于通算融合（MC2）算子验证多卡通信仿真（UBMEM 场景），可参考[基于 MoeDistributeDispatchV2 样例的多卡通信仿真（UBMEM 场景）](./mc2_communication_sim.md)。

如需了解如何从仿真报告中定位缺少同步保护的 RAW/WAR/WAW 冲突，可参考[基于数据竞争检测报告定位 RAW/WAR/WAW 问题](./data_race_detection.md)。

## VF（Vector Function）性能优化

### 概述

展示如何通过 NPUSim 工具的性能分析报告，分析 VF 算子的瓶颈点，并实现算子的性能优化。

### 操作步骤

1. 编译 [rms_norm_quant_story](https://gitcode.com/cann/cann-samples/tree/master/Samples/2_Performance/rms_norm_quant_story) 样例算子。进入 `cann-samples` 仓库中的 `Samples/2_Performance/rms_norm_quant_story` 目录，在 `src/0_naive.asc` 和 `src/5_ub_utilization.asc` 各自的 `main()` 中找到 `xShape = {a, r}` 之前的 `size_t a` 和 `size_t r` 定义。`a` 是输入矩阵的行数，`r` 是每行的元素数，也是 RMS 归约的长度。将两个文件中的定义都改为以下值，以便步骤 2 和步骤 4 用相同的输入规模对照。

   ```cpp
   size_t a = 256;
   size_t r = 512;
   ```

   ```bash
   # 进入项目根目录，执行编译
   cd ~/cann-samples
   cmake -S . -B build -DNPU_ARCH=dav-3510
   cmake --build build --target rms_norm_quant_story
   ```

2. 运行 rms_norm_quant_0_naive 仿真，分析对应的性能报告，指令流水图说明可参考[用户指南](../user_guide/01_user_guide.md#指令流水图)，AI Core 利用率等其他报告的说明可参考[用户指南](../user_guide/01_user_guide.md#ai-core-利用率报告)。

   ```bash
   # 进入样例构建目录
   cd build/Samples/2_Performance/rms_norm_quant_story
   # 运行仿真
   npusim record -s Ascend950 ./rms_norm_quant_0_naive -g
   ```

   使用 Perfetto 打开`trace_core0.json`，查看 core0 的指令流水。下图中只有 core0 的 AIV0 在运行，VF 执行 IPC 约为 0.3（示例数值仅供参考，以本次报告中的 IPC 为准），数据搬运与计算交替执行、无重叠。

   ![优化前的指令流水图](images/rms_native_0.png)

3. 针对上述的问题，可以采用 Gamma 预加载、多核并行、寄存器数据流、Double Buffer、UB 多行批处理等方式进行算子的优化，具体优化代码可以参考[rms_norm_quant_story](https://gitcode.com/cann/cann-samples/tree/master/Samples/2_Performance/rms_norm_quant_story)样例。

4. 运行步骤 1 中已调整输入维度的 `rms_norm_quant_5_ub_utilization`，查看优化后的仿真结果。

   ```bash
   npusim record -s Ascend950 ./rms_norm_quant_5_ub_utilization -g
   ```

   使用 Perfetto 打开`trace_core0.json`，查看 core0 的指令流水。下图中 AIV0 和 AIV1 均在运行，VF 执行 IPC 约为 1.4（示例数值仅供参考，以本次报告中的 IPC 为准），数据搬运与计算有重叠。

   ![优化后的指令流水图](images/rsm_ub_5.png)

## matmul 性能优化

### 概述

展示如何通过 NPUSim 工具的性能分析报告，分析 matmul 算子的瓶颈点，并实现算子的性能优化。

### 操作步骤

1. 编译 [matmul](https://gitcode.com/cann/cann-samples/tree/master/Samples/2_Performance/matmul_story/matmul_tutorials) 样例并生成输入数据。先在 `cann-samples` 仓库根目录使用 `requirements.txt` 安装 Python 依赖。`NPU_ARCH=dav-3510` 对应 Ascend 950，CMake 会将本教程的可执行文件和 `gen_data.py` 安装到 `build_out/2_Performance/matmul_story/matmul_tutorials/arch35`。以下步骤均假定仓库克隆于 `~/cann-samples`。

   ```bash
   # 进入 cann-samples 仓库根目录
   cd ~/cann-samples
   python3 -m pip install -r requirements.txt
   cmake -S . -B build -DNPU_ARCH=dav-3510
   cmake --build build --parallel
   cmake --install build --prefix ./build_out
   cd build_out/2_Performance/matmul_story/matmul_tutorials/arch35
   # 生成输入数据与 CPU golden
   python3 gen_data.py 256 256 256
   ```

2. 在 `arch35` 安装目录中运行 `matmul_tutorial_mxfp4_base` 仿真，使用步骤 1 生成的输入数据。

   ```bash
   cd ~/cann-samples/build_out/2_Performance/matmul_story/matmul_tutorials/arch35 || exit 1
   npusim record -s Ascend950 ./matmul_tutorial_mxfp4_base -u '256 256 256' -g
   ```

   查看 core0 的指令流水图，使用 Perfetto 打开 trace_core0.json，可以看到 GM→L1 搬运与 L1→L0 搬运及 MMAD 计算 完全串行，流水没有重叠，硬件利用率低下。

3. 针对上述问题，可以采用 Double-Buffer、SWAT 调度优化等方法进行算子性能优化，具体参考[matmul_story](https://gitcode.com/cann/cann-samples/tree/master/Samples/2_Performance/matmul_story/matmul_tutorials)样例代码。

4. 回到同一个 `arch35` 安装目录，运行 `matmul_tutorial_mxfp4_a_fullload` 仿真，对照优化结果。

   ```bash
   cd ~/cann-samples/build_out/2_Performance/matmul_story/matmul_tutorials/arch35 || exit 1
   npusim record -s Ascend950 ./matmul_tutorial_mxfp4_a_fullload -u '256 256 256' -g
   ```

   查看 core0 的指令流水图，使用 Perfetto 打开 trace_core0.json，可以看到流水已经并行，硬件利用率提升。
