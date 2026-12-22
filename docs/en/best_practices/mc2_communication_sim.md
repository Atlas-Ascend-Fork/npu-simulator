# Multi-Chip Communication Simulation Based on the MoeDistributeDispatchV2 Sample (UBMEM Scenario)

## Overview

Operators that perform EP (Expert Parallelism) domain AllToAllV communication on token data (such as `MoeDistributeDispatchV2` and `MoeDistributeCombineV2`), and communication-compute fusion (MC2) operators such as AllGatherMatmul and MatmulAllReduce, involve multi-device communication even in a single operator invocation. NPUSim supports **multi-chip communication simulation** for these operators: it brings up N virtual chips in the CPU simulation environment, with the communication links handled by the HCCL mock library bundled with the CANN package. Without a real network, functional verification and instruction-level performance data collection can be completed.

**Scope of application**:

- Multi-chip communication simulation currently supports only the **UBMEM scenario** (multi-chip communication with the communication memory located in UBMEM); non-UBMEM scenarios are not yet supported;
- Only the **single-process multi-thread** form is supported: the user application must create one thread per chip within a single process (for example, one `std::thread` per chip in the sample in this document); the multi-process form is not yet supported.

Currently supported simulation chips: `Ascend950` / `Ascend950DT` (specified with `-s`); only 2p/4p/8p are supported.

This document uses the `MoeDistributeDispatchV2` single-operator invocation case in the ops-transformer repository as an example to walk through the full "compilation → dual-chip simulation → multi-chip report" process.

## Environment Requirements

1. Install the CANN package and run `source ${install_path}/ascend-toolkit/set_env.sh`. Multi-chip simulation depends on three components in the package: `tools/simulator/Ascend950PR_9589/camodel` (the simulator), `tools/simulator/bin/libcannsim_helper.so` (the collection library, which must match the npusim version), and `tools/simulator/dav_3510/camodel/libhccl_fwk_camodel.so` (the communication mock library).
2. The Python runtime SQLite must be >= 3.25 (the contract DB and report SQL use window functions). Check command:

   ```bash
   python3 -c 'import sqlite3; print(sqlite3.sqlite_version)'
   ```

3. To use the latest code of this repository, refer to the [Quick Installation Guide](../quick_start/quick_install.md) for an overwrite installation.

## Preparing the Sample

The sample comes from `mc2/moe_distribute_dispatch_v2/examples/` in the ops-transformer repository (`test_aclnn_moe_distribute_dispatch_v2.cpp`, with the A5 path using `EP_WORLD_SIZE=2`, that is, dual chips).

**Case modification notes**: the timeout parameters of `aclrtSynchronizeStreamWithTimeout` in the case are set for on-board speed by default. Simulation executes much slower than on-board execution, so the synchronization wait time increases accordingly; if the timeout parameters are not increased, the case fails due to timeout in the simulation environment. Before running with simulation, increase all timeout parameters in the case (adjusted to `3000000`, in ms, in this example):

```cpp
ret = aclrtSynchronizeStreamWithTimeout(args.dispatchV2Stream, 3000000);
```

MC2 operators involve HCCL and multi-threading, so CMakeLists.txt needs the following in addition to ordinary single-chip cases:

```cmake
find_package(Threads REQUIRED)
target_link_libraries(opapi_test PRIVATE
    ${ASCEND_PATH}/lib64/libascendcl.so
    ${ASCEND_PATH}/lib64/libnnopbase.so
    ${ASCEND_PATH}/lib64/libopapi_math.so
    ${ASCEND_PATH}/lib64/libopapi_transformer.so
    ${ASCEND_PATH}/lib64/libc_sec.so
    -Wl,--no-as-needed
    ${ASCEND_PATH}/lib64/libhccl.so
    ${ASCEND_PATH}/lib64/libhccl_fwk.so
    ${CMAKE_THREAD_LIBS_INIT})
```

For the complete compilation procedure, see the "Building and Running Samples" documentation in the ops-transformer repository. Core commands:

```bash
source ${install_path}/ascend-toolkit/set_env.sh
cd <*directory containing CMakeLists.txt*> && mkdir -p build && cd build
cmake ../ -DCMAKE_CXX_COMPILER=g++ -DCMAKE_SKIP_RPATH=TRUE
make    # Artifact: bin/opapi_test
```

## Running the Multi-Chip Simulation

The `main()` of this case reads the environment variable `ENV_DEV_NUM` to verify the number of available chips (it exits directly if the number is less than 2), so export it before running. Then one command completes the dual-chip simulation:

```bash
export ENV_DEV_NUM=2
npusim record ./opapi_test -s Ascend950 -n all --chip 2
```

| Argument | Description |
| --- | --- |
| `--chip 2` | Number of simulated chips in the communicator; when >1, the multi-chip communication simulation stack is automatically enabled (if not specified, `$CAMODEL_SIM_RANK_SIZE` is read, defaulting to 1) |
| `-n all` | Enables instruction logs for all AI cores (core 0 only by default) |
| `-s Ascend950` | Simulation chip version |

Simulation success indicators (`npusim.log` and the console):

```text
[INFO] device_0 aclnnMoeDistributedispatchV2 and aclnnMoeDistributecombineV2 execute successfully.
[INFO] device_1 aclnnMoeDistributedispatchV2 and aclnnMoeDistributecombineV2 execute successfully.
Simulation SUCCESS · run time 185.5s
```

## Artifact Analysis

Multi-chip collection artifacts are archived by chip, with the following layout:

```text
npusim_{timestamp}_opapi_test
├── npusim.log
└── record
    ├── chip0/                            # Chip 0
    │   ├── 0000_entry_kernel_400.db      # Dispatch-stage kernel (by launch order)
    │   └── 0003_entry_kernel_20.db       # Combine-stage kernel
    ├── chip1/                            # Chip 1
    │   ├── 0001_entry_kernel_400.db
    │   └── 0002_entry_kernel_20.db
    └── cannsim_helper.log
```

Single-chip simulation (`--chip 1` or default) does not create the `chip{N}/` subdirectories; DBs are laid out flat under `record/`. `npusim report` automatically recognizes both layouts.

## Generating the Multi-Chip Report

```bash
npusim report -e npusim_{timestamp}_opapi_test -n all -m
```

`report` automatically detects the `record/chip{N}/` layout and enters multi-chip mode, reusing the single-chip report pipeline for each chip, and supports `-m` to generate cross-core merged pipeline diagrams:

```text
report
├── chip0_result/                          # Chip 0 report (per-kernel, per-core reports under results/)
├── chip1_result/
├── chip0_result/trace_chip0_kernel0.json  # Cross-core merged pipeline within one chip (one per kernel)
├── chip1_result/trace_chip1_kernel1.json
└── trace_allchips.json                    # Global merged pipeline of all chips and all kernels
```

The process pid of the merged artifact is named `CHIP{c}.KERNEL{k}.CORE{n}.{family}` (for example `CHIP0.KERNEL0.CORE0.AIC`). You can open `trace_allchips.json` directly in Perfetto (chrome://tracing) to observe the parallel behavior of the two chips.

## Report Viewing Focus

- **Load balance between the two chips**: compare the timeline coverage and density of each family of `CHIP0.*` and `CHIP1.*`;
- **Communication operator ratio**: the ratio of the Task Duration of the dispatch/combine kernels to that of the computation kernels;
- **Synchronization detection**: `chip{N}_result/sync_instruction_detection_report.txt` reports intra-chip synchronization violations (2212/1884 items in this example, with all 32 cores of both chips enabled).

## Frequently Asked Questions

**Q: the case exits as soon as it starts, prompting you to check ENV_DEV_NUM?**
The sample itself verifies the number of available chips. Run `export ENV_DEV_NUM=2` (>= the number of chips) before running it.

**Q: the case fails with a synchronization wait timeout during simulation?**
Simulation is much slower than on-board execution. See the timeout parameter modification notes in "Preparing the Sample", increase the timeout of `aclrtSynchronizeStreamWithTimeout`, and run it again.

**Q: `--chip` reports "no camodel template supports chip count N"?**
The bundled topology templates support at most 8 chips. For more chips, create your own topology template and specify it with `CAMODEL_CONFIG_PATH`.

**Q: `.ccbak` files appear in CANN lib64 or HCCL behaves abnormally after the simulation is interrupted?**
When the process is killed by SIGKILL, the HCCL mock symbolic link is not automatically restored. Rename `libhccl.so.ccbak` back to `libhccl.so` (or restore the original symbolic link).

**Q: a helper version mismatch error?**
`libcannsim_helper.so` must exactly match the npusim wheel version (for example, both 0.8.0). After upgrading npusim, replace the helper in the CANN package accordingly.

## Precautions

- Simulation is much slower than on-board execution (about 3 minutes in this example, with all cores of both chips enabled). Estimate the duration before increasing the chip/core count, and increase the synchronization wait timeout in the case accordingly;
- `--chip N` must match the world size of `HcclCommInitAll` in the case; a smaller N blocks the run, and a larger N wastes simulation time;
- When -n is omitted, report automatically falls back to core 0; multi-core analysis must be consistent on both the record and report sides.
