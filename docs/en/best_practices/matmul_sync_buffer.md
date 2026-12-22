# Observing Synchronization and Buffer Dependencies Based on the Matmul Sample

## Overview

This document uses `Samples/0_Introduction/matmul` from [CANN Samples](https://gitcode.com/cann/cann-samples) as an example to describe how to quickly run a simulation with a small shape and observe the two types of synchronization behaviors `SET_FLAG` / `WAIT_FLAG` and `GET_BUF` / `RLS_BUF` in NPUSim reports. For background on synchronization control, see the [synchronization control introduction](https://www.hiascend.com/document/detail/zh/CANNCommunityEdition/latest/API/ascendcopapi/atlasascendc_api_07_0179.html) in the CANN documentation.

The original `matmul` sample already contains `AscendC::SetFlag` / `AscendC::WaitFlag`, which is suitable for demonstrating `SET_FLAG` / `WAIT_FLAG`. To also observe `GET_BUF` / `RLS_BUF` and their pipeline links, insert `AscendC::Mutex::Lock` / `AscendC::Mutex::Unlock` in the two transfer stages (GM to L1 and L1 to L0) respectively, and have the two groups of APIs use the same mutex ID.

## API and Instruction Mapping

| Target Instruction | AscendC API | CANN Documentation | Description |
| --- | --- | --- | --- |
| `SET_FLAG` | `AscendC::SetFlag` | [SetFlag/WaitFlag(ISASI)](https://www.hiascend.com/document/detail/zh/CANNCommunityEdition/latest/API/ascendcopapi/atlasascendc_api_07_0270.html) | Notifies the target pipe that an event has arrived; must be used in pairs with wait. |
| `WAIT_FLAG` | `AscendC::WaitFlag` | [SetFlag/WaitFlag(ISASI)](https://www.hiascend.com/document/detail/zh/CANNCommunityEdition/latest/API/ascendcopapi/atlasascendc_api_07_0270.html) | Waits for the specified event, preventing a standalone wait from causing long waits. |
| `GET_BUF` | `AscendC::Mutex::Lock` | [Lock(ISASI)](https://www.hiascend.com/document/detail/zh/CANNCommunityEdition/latest/API/ascendcopapi/atlasascendc_api_07_00134.html) | Corresponds to the underlying `get_buf`, used to acquire the specified buffer resource. |
| `RLS_BUF` | `AscendC::Mutex::Unlock` | [Unlock(ISASI)](https://www.hiascend.com/document/detail/zh/CANNCommunityEdition/latest/API/ascendcopapi/atlasascendc_api_07_00135.html) | Corresponds to the underlying `rls_buf`, used to release the specified buffer resource. |

`AscendC::SetFlag` / `AscendC::WaitFlag` use the `HardEvent` template argument to describe the source pipeline and target pipeline. `AscendC::Mutex::Lock<pipe>(mutexId)` / `AscendC::Mutex::Unlock<pipe>(mutexId)` use the template argument to describe the pipeline where the current API resides, and use `mutexId` to describe the buffer resource to acquire or release.

### Parameters

`AscendC::SetFlag` / `AscendC::WaitFlag`:

- `event`: a template argument of the `HardEvent` type, whose name format is "source pipeline_target pipeline", for example `MTE2_MTE1`.
- `eventID`: an event ID of the `int32_t` type. When `TPipe` and `TQue` are used, it can be obtained with `AllocEventID` or `FetchEventID`; in static tensor programming, it is managed by the developer, but 6 and 7 cannot be used. The range given in the documentation is 0-3 or 0-7, and the specific value range depends on the product model.

`AscendC::Mutex::Lock` / `AscendC::Mutex::Unlock`:

- `pipe`: a template argument that indicates the pipeline type where the API resides, for example `PIPE_MTE2` or `PIPE_MTE1`.
- `id`: a `MutexID` for pipeline synchronization management. It can be user-defined, in the range 0-27; it can also be acquired and released with `AllocMutexID` / `ReleaseMutexID`.

## Preparing the Sample

First prepare CANN and NPUSim as instructed in the [Quick Installation Guide](../quick_start/quick_install.md), and load the CANN environment as instructed in [Quick Start](../quick_start/quick_start.md#configuring-environment-variables).

`cannsim_helper` is the collection library `libcannsim_helper.so` provided with the CANN package, searched from `$ASCEND_TOOLKIT_HOME/tools/simulator/bin/` by default. The collection library must match the NPUSim wheel version; for a custom installation location, use `CANNSIM_HELPER_LIB` to specify the full path of the library file.

Go to the root directory of the `cann-samples` repository and compile `matmul`:

```bash
cd ~/cann-samples
cmake -S . -B build -DNPU_ARCH=dav-3510
cmake --build build --target matmul
cp ./Samples/0_Introduction/matmul/scripts/* ./build/Samples/0_Introduction/matmul/
cd ./build/Samples/0_Introduction/matmul
```

To shorten the simulation time, it is recommended that you use a small shape within one output tile first:

```bash
npusim record ./matmul -s Ascend950 -u '16 16 16' -g -n 0 -o out_put
```

The `matmul` sample kernel internally uses fixed `baseM = 256`, `baseN = 256`, and `baseK = 256 / sizeof(T)`. When `m` and `n` are less than 256 and `k` does not exceed `baseK`, the kernel needs to process only one output tile, which is suitable for quickly verifying whether the synchronization instructions are recorded.

## Observing the Original set/wait

The original `Samples/0_Introduction/matmul/main.asc` has already inserted set/wait at multiple pipeline stages:

```cpp
AscendC::SetFlag<AscendC::HardEvent::MTE1_MTE2>(tool::ZERO_FLAG);
AscendC::SetFlag<AscendC::HardEvent::M_MTE1>(tool::ZERO_FLAG);
AscendC::SetFlag<AscendC::HardEvent::FIX_M>(tool::ZERO_FLAG);
```

In this example, the GM to L1 transfer is in the MTE2 pipeline, and the subsequent L1 to L0 transfer is in the MTE1 pipeline. Therefore, after the GM to L1 transfer completes, the code notifies the subsequent L1 to L0 transfer through the `MTE2_MTE1` event:

```cpp
AscendC::Te::Copy(copyGM2L1, tensorAL1, tensorAGmTile);
AscendC::Te::Copy(copyGM2L1, tensorBL1, tensorBGmTile);

AscendC::SetFlag<AscendC::HardEvent::MTE2_MTE1>(tool::ZERO_FLAG);
AscendC::WaitFlag<AscendC::HardEvent::MTE2_MTE1>(tool::ZERO_FLAG);
```

After the L1 to L0 transfer completes, the `MTE1_M` event is used to notify MMAD:

```cpp
AscendC::Te::Copy(copyL12L0A, tensorAL0, tensorAL1Tile);
AscendC::Te::Copy(copyL12L0B, tensorBL0, tensorBL1Tile);

AscendC::SetFlag<AscendC::HardEvent::MTE1_M>(tool::ZERO_FLAG);
AscendC::WaitFlag<AscendC::HardEvent::MTE1_M>(tool::ZERO_FLAG);
```

After the simulation completes, search for `SET_FLAG` and `WAIT_FLAG` in the generated reports or Perfetto tracing files. NPUSim identifies paired flag dependencies based on the execution pipe, consumer pipe, event ID, and core ID, so even when the same event ID is reused, the dependencies can still be chained in chronological order.

## Inserting get_buf/rls_buf

The original `matmul` does not directly generate `GET_BUF` / `RLS_BUF`. To demonstrate both the instructions and the buffer dependency flow based on this sample, add two groups of AscendC APIs:

- In the MTE2 pipeline, use `Lock<PIPE_MTE2>` / `Unlock<PIPE_MTE2>` to enclose the GM to L1 transfer.
- In the MTE1 pipeline, use `Lock<PIPE_MTE1>` / `Unlock<PIPE_MTE1>` to enclose the subsequent L1 to L0 transfer.

The `Lock` / `Unlock` within each pipe form a pair by themselves, and the two groups of APIs share the same `MutexID`. The original `MTE2_MTE1` set/wait guarantees the order of the two transfer stages. When using a custom `MutexID`, do not use the related APIs in `TQue`, `TQueBind`, or `TBufPool` at the same time.

To observe the buffer dependency between the GM to L1 and L1 to L0 stages, first add the custom mutex ID `10` in the `tool` namespace:

```cpp
constexpr static uint8_t GM2L1_MUTEX_ID = 10;
```

If the compiler reports that `AscendC::Mutex` is undefined, add the AscendC base header file in the include section according to the project path:

```cpp
#include "kernel_operator.h"
```

First insert the MTE2 `Lock` / `Unlock` in the GM to L1 transfer section of `MatmulKernel`. It is recommended that you place it after `WaitFlag<MTE1_MTE2>` and before `SetFlag<MTE2_MTE1>`:

```cpp
AscendC::WaitFlag<AscendC::HardEvent::MTE1_MTE2>(tool::ZERO_FLAG);

AscendC::Mutex::Lock<PIPE_MTE2>(tool::GM2L1_MUTEX_ID);

auto copyGM2L1 = AscendC::Te::MakeCopy(AscendC::Te::CopyGM2L1{});
auto layoutAL1 = AscendC::Te::MakeLayoutAL1<T>{}(curM, curGmAKL1);
auto tensorAL1 = AscendC::Te::MakeTensor(
    AscendC::Te::MakeMemPtr<AscendC::Te::Location::L1, T>(l1BufferAOffset), layoutAL1);
auto tensorAGmTile =
    tensorAGmBlock.Slice(AscendC::Te::MakeCoord(0, iter0 * kL1), AscendC::Te::MakeShape(curM, curGmAKL1));
AscendC::Te::Copy(copyGM2L1, tensorAL1, tensorAGmTile);

auto layoutBL1 = AscendC::Te::MakeLayoutBL1<T>{}(curGmBKL1, curN);
auto tensorBL1 = AscendC::Te::MakeTensor(
    AscendC::Te::MakeMemPtr<AscendC::Te::Location::L1, T>(l1BufferBOffset), layoutBL1);
auto tensorBGmTile =
    tensorBGmBlock.Slice(AscendC::Te::MakeCoord(iter0 * kL1, 0), AscendC::Te::MakeShape(curGmBKL1, curN));
AscendC::Te::Copy(copyGM2L1, tensorBL1, tensorBGmTile);

AscendC::Mutex::Unlock<PIPE_MTE2>(tool::GM2L1_MUTEX_ID);

AscendC::SetFlag<AscendC::HardEvent::MTE2_MTE1>(tool::ZERO_FLAG);
AscendC::WaitFlag<AscendC::HardEvent::MTE2_MTE1>(tool::ZERO_FLAG);
```

Then insert the MTE1 `Lock` / `Unlock` in the immediately following L1 to L0 transfer section:

```cpp
for (uint16_t iter1 = 0; iter1 < kL0IterNum; ++iter1) {
    AscendC::WaitFlag<AscendC::HardEvent::M_MTE1>(tool::ZERO_FLAG);

    AscendC::Mutex::Lock<PIPE_MTE1>(tool::GM2L1_MUTEX_ID);

    uint64_t curKL0 = (iter1 + 1 == kL0IterNum) ? tailKL0 : baseK;
    auto copyL12L0A = AscendC::Te::MakeCopy(AscendC::Te::CopyL12L0A{});
    auto copyL12L0B = AscendC::Te::MakeCopy(AscendC::Te::CopyL12L0B{});
    // Keep the construction code of tensorAL0, tensorBL0, tensorAL1Tile, and tensorBL1Tile from the original sample.
    AscendC::Te::Copy(copyL12L0A, tensorAL0, tensorAL1Tile);
    AscendC::Te::Copy(copyL12L0B, tensorBL0, tensorBL1Tile);

    AscendC::Mutex::Unlock<PIPE_MTE1>(tool::GM2L1_MUTEX_ID);

    AscendC::SetFlag<AscendC::HardEvent::MTE1_M>(tool::ZERO_FLAG);
    AscendC::WaitFlag<AscendC::HardEvent::MTE1_M>(tool::ZERO_FLAG);
    // Keep the MMAD code from the original sample.
}
```

Rebuild and run the simulation with a small shape:

```bash
cd ~/cann-samples
cmake --build build --target matmul
cp ./Samples/0_Introduction/matmul/scripts/* ./build/Samples/0_Introduction/matmul/
cd ./build/Samples/0_Introduction/matmul
npusim record ./matmul -s Ascend950 -u '16 16 16' -g -n 0 -o out_put
```

Search for `GET_BUF` and `RLS_BUF` in the report. In the tracing, `GET_BUF` indicates that the current pipe attempts to acquire the specified buffer ID, and `RLS_BUF` indicates the release of the same buffer ID. This example expects the following order:

```text
GET_BUF  PIPE:MTE2  bufId:0xa  cnt:0
RLS_BUF  PIPE:MTE2  bufId:0xa  cnt:0
GET_BUF  PIPE:MTE1  bufId:0xa  cnt:0x1
RLS_BUF  PIPE:MTE1  bufId:0xa  cnt:0x1
```

The pipeline diagram links the MTE2 `RLS_BUF` to the MTE1 `GET_BUF`, indicating that MTE1 depends on the completion of the MTE2 release before acquiring the same buffer.

Although this example has two groups of `GET_BUF` / `RLS_BUF`, only one buffer dependency link is generated. This is because the link represents the wait relationship between two resource occupations, not the `GET_BUF` to `RLS_BUF` within the same occupation:

```text
MTE2 GET_BUF(cnt=0)       *first acquisition, no preceding dependency*
MTE2 RLS_BUF(cnt=0)
        |
        +----------------> MTE1 GET_BUF(cnt=1)
                           MTE1 RLS_BUF(cnt=1)   *no subsequent acquirer*
```

Before the first `GET_BUF`, no other pipeline occupies the mutex ID, so there is no incoming link; after the last `RLS_BUF`, there is no new `GET_BUF`, so there is no outgoing link. For the same mutex ID acquired sequentially `N` times, at most `N-1` `RLS_BUF(cnt=n) -> GET_BUF(cnt=n+1)` links are formed.

## Verification Results

The verification result of this cross-pipeline example is as follows:

| Case | Result | Key Instructions |
| --- | --- | --- |
| AscendC API cross-pipeline example, `16 16 16` | Compilation, simulation, accuracy verification, and report all pass | `GET_BUF=2` and `RLS_BUF=2`; a buffer dependency flow from the MTE2 `RLS_BUF` to the MTE1 `GET_BUF` is generated |

The maximum absolute error of the accuracy verification above is 0. The actual instruction order of the cross-pipeline example is MTE2 `GET_BUF(cnt=0)`, MTE2 `RLS_BUF(cnt=0)`, MTE1 `GET_BUF(cnt=1)`, and MTE1 `RLS_BUF(cnt=1)`.

The verification log contains `cannsim_helper enabled` and `Found cannsim_helper DB input`, indicating that the helper injection and the report reading the DB have both taken effect. In the current environment, `compare_instr_bin_db.py` cannot parse the generated `instr.bin`; all 689 records are `decode_regex_miss`, so the script's `missing_expected_exec_ids=0` cannot be used to determine DB integrity. The instruction counts in the preceding table come from direct queries on the `ExecutedInstructions` table in the helper DB.

## Report Viewing Focus

1. Open the generated `trace_core*.json` and search for the following instruction names in Perfetto:

   ```text
   SET_FLAG
   WAIT_FLAG
   GET_BUF
   RLS_BUF
   ```

2. Check whether the original `SET_FLAG` / `WAIT_FLAG` are linked in the order of MTE2 to MTE1, MTE1 to M, and M to FIXP. If the wait time of `WAIT_FLAG` is long, the consumer pipe arrives too early and the producer pipe has not finished.

3. Check whether the `GET_BUF` / `RLS_BUF` of MTE2 and MTE1 use the same buffer ID, and confirm that a `Pipe dependency (buffers)` link appears between the MTE2 `RLS_BUF` and the MTE1 `GET_BUF`. If `GET_BUF` and `RLS_BUF` are not paired, or the intermediate path has an early return or a branch that skips the release, a subsequent `GET_BUF` with the same buffer ID may wait unnecessarily.

4. A small shape is suitable for verifying whether instructions appear and the flag dependencies. Whether a buffer dependency flow is generated depends on the actual execution order of `GET_BUF` / `RLS_BUF` and cannot be determined only by the shape or the instruction count.

## Frequently Asked Questions

- Cannot find the `AscendC::Mutex` definition: confirm that the current CANN version and target architecture support the Mutex(ISASI) APIs, and add the AscendC base API header files such as `kernel_operator.h` according to the project include conventions.
- Duplicate template definitions such as `max` and `min` when compiling the Tensor API: this is usually a version mismatch between CANN and `third_party/ops-tensor`. Switch to the matching CANN package and reconfigure the build directory.
- Only `SET_FLAG` / `WAIT_FLAG` in the report, without `GET_BUF` / `RLS_BUF`: confirm that `AscendC::Mutex::Lock` / `AscendC::Mutex::Unlock` have been inserted and the `matmul` target has been rebuilt.
- Abnormally long `WAIT_FLAG` waits: check whether the pipes and event IDs of set and wait are consistent.
- Abnormally long `GET_BUF` waits: check whether `Unlock` with the same `GM2L1_MUTEX_ID` is always executed, and avoid locking without unlocking.

## Precautions

If you repeatedly lock/unlock with the same mutex ID only within the same pipe (for example `PIPE_MTE2`), the report may contain multiple groups of `GET_BUF` / `RLS_BUF` instructions, but the pipeline diagram does not necessarily generate buffer dependency links. The analyzer needs to observe that the `RLS_BUF` of the previous count occurs before the `GET_BUF` of the next count; with asynchronous execution in the same pipeline, a later `GET_BUF` may appear before the preceding `RLS_BUF`, making pairing impossible. To display links stably, use the verified cross-pipeline handover from MTE2 to MTE1 in this document, and rely on the actual execution order in the trace.
