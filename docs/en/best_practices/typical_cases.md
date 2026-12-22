# Typical Cases

The cases described in this chapter all come from the [CANN Samples](https://gitcode.com/cann/cann-samples) repository. You can first follow the [Environment Installation](../quick_start/quick_install.md) section to install the corresponding running environment and download the sample code.

```bash
git clone https://gitcode.com/cann/cann-samples.git
```

To observe `SET_FLAG` / `WAIT_FLAG` and `GET_BUF` / `RLS_BUF` based on `Samples/0_Introduction/matmul`, see [Observing Synchronization and Buffer Dependencies Based on the Matmul Sample](./matmul_sync_buffer.md).

To verify multi-chip communication simulation (UBMEM scenario) based on communication-compute fusion (MC2) operators, see [Multi-Chip Communication Simulation Based on the MoeDistributeDispatchV2 Sample (UBMEM Scenario)](./mc2_communication_sim.md).

To learn how to locate RAW/WAR/WAW conflicts without synchronization protection from simulation reports, see [Locating RAW/WAR/WAW Problems Based on the Data Race Detection Report](./data_race_detection.md).

## VF (Vector Function) Performance Optimization

### Overview

This section shows how to analyze the bottleneck points of a VF operator through the performance analysis report of the NPUSim tool and optimize the operator performance.

### Procedure

1. Compile the [rms_norm_quant_story](https://gitcode.com/cann/cann-samples/tree/master/Samples/2_Performance/rms_norm_quant_story) sample operator. Go to the `Samples/2_Performance/rms_norm_quant_story` directory in the `cann-samples` repository, and find the `size_t a` and `size_t r` definitions before `xShape = {a, r}` in the `main()` of both `src/0_naive.asc` and `src/5_ub_utilization.asc`. `a` is the number of rows of the input matrix, and `r` is the number of elements per row, which is also the RMS reduction length. Change the definitions in both files to the following values so that steps 2 and 4 compare with the same input scale.

   ```cpp
   size_t a = 256;
   size_t r = 512;
   ```

   ```bash
   # Go to the project root directory and build
   cd ~/cann-samples
   cmake -S . -B build -DNPU_ARCH=dav-3510
   cmake --build build --target rms_norm_quant_story
   ```

2. Run the rms_norm_quant_0_naive simulation and analyze the corresponding performance report. For the instruction pipeline diagram, see the [User Guide](../user_guide/01_user_guide.md#instruction-pipeline-diagram); for other reports such as AI Core utilization, see the [User Guide](../user_guide/01_user_guide.md#ai-core-utilization-report).

   ```bash
   # Go to the sample build directory
   cd build/Samples/2_Performance/rms_norm_quant_story
   # Run the simulation
   npusim record -s Ascend950 ./rms_norm_quant_0_naive -g
   ```

   Open `trace_core0.json` with Perfetto to view the instruction pipeline of core 0. In the following figure, only AIV0 of core 0 is running, the VF execution IPC is about 0.3 (the example value is for reference only; the IPC in this report prevails), and data transfers and computation execute alternately without overlap.

   ![Instruction pipeline diagram before optimization](images/rms_native_0.png)

3. To address the preceding problems, optimize the operator with methods such as Gamma preloading, multi-core parallelism, register data flow, double buffering, and UB multi-row batching. For the specific optimized code, see the [rms_norm_quant_story](https://gitcode.com/cann/cann-samples/tree/master/Samples/2_Performance/rms_norm_quant_story) sample.

4. Run `rms_norm_quant_5_ub_utilization` with the input dimensions adjusted in step 1 to view the optimized simulation result.

   ```bash
   npusim record -s Ascend950 ./rms_norm_quant_5_ub_utilization -g
   ```

   Open `trace_core0.json` with Perfetto to view the instruction pipeline of core 0. In the following figure, both AIV0 and AIV1 are running, the VF execution IPC is about 1.4 (the example value is for reference only; the IPC in this report prevails), and data transfers and computation overlap.

   ![Instruction pipeline diagram after optimization](images/rsm_ub_5.png)

## matmul Performance Optimization

### Overview

This section shows how to analyze the bottleneck points of a matmul operator through the performance analysis report of the NPUSim tool and optimize the operator performance.

### Procedure

1. Compile the [matmul](https://gitcode.com/cann/cann-samples/tree/master/Samples/2_Performance/matmul_story/matmul_tutorials) sample and generate the input data. First install the Python dependencies with `requirements.txt` in the root directory of the `cann-samples` repository. `NPU_ARCH=dav-3510` corresponds to Ascend 950, and CMake installs the executable files of this tutorial and `gen_data.py` to `build_out/2_Performance/matmul_story/matmul_tutorials/arch35`. The following steps assume that the repository is cloned to `~/cann-samples`.

   ```bash
   # Go to the root directory of the cann-samples repository
   cd ~/cann-samples
   python3 -m pip install -r requirements.txt
   cmake -S . -B build -DNPU_ARCH=dav-3510
   cmake --build build --parallel
   cmake --install build --prefix ./build_out
   cd build_out/2_Performance/matmul_story/matmul_tutorials/arch35
   # Generate the input data and CPU golden results
   python3 gen_data.py 256 256 256
   ```

2. Run the `matmul_tutorial_mxfp4_base` simulation in the `arch35` installation directory, using the input data generated in step 1.

   ```bash
   cd ~/cann-samples/build_out/2_Performance/matmul_story/matmul_tutorials/arch35 || exit 1
   npusim record -s Ascend950 ./matmul_tutorial_mxfp4_base -u '256 256 256' -g
   ```

   View the instruction pipeline diagram of core 0 by opening trace_core0.json with Perfetto. You can see that the GM→L1 transfer, the L1→L0 transfer, and the MMAD computation are fully serial, the pipelines do not overlap, and the hardware utilization is low.

3. To address the preceding problems, optimize the operator performance with methods such as double buffering and SWAT scheduling optimization. For details, see the [matmul_story](https://gitcode.com/cann/cann-samples/tree/master/Samples/2_Performance/matmul_story/matmul_tutorials) sample code.

4. Go back to the same `arch35` installation directory and run the `matmul_tutorial_mxfp4_a_fullload` simulation to compare the optimization result.

   ```bash
   cd ~/cann-samples/build_out/2_Performance/matmul_story/matmul_tutorials/arch35 || exit 1
   npusim record -s Ascend950 ./matmul_tutorial_mxfp4_a_fullload -u '256 256 256' -g
   ```

   View the instruction pipeline diagram of core 0 by opening trace_core0.json with Perfetto. You can see that the pipelines are now parallel and the hardware utilization is improved.
