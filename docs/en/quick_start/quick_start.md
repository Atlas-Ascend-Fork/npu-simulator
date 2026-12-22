# Quick Start

This document demonstrates the core features of the NPUSim tool based on the simple addition operator (vector_add) built into this repository, helping beginners intuitively appreciate the efficiency and convenience it brings to operator development.

## Before You Start

The vector_add sample used in this chapter is built into the [tests/st/Samples/0_Introduction/vector_add](../../../tests/st/Samples/0_Introduction/vector_add/main.asc) directory of this repository. You do not need to download it from an external repository.

## Environment Preparation

Follow the [Quick Installation Guide](./quick_install.md) to prepare the environment first.

## Configuring Environment Variables

Select a proper command as needed to make the environment variables take effect.

```bash
# Installed in the default path, using the root user as an example (for non-root users, replace /usr/local with ${HOME})
source /usr/local/Ascend/cann/set_env.sh
# Installed in a specified path
# source ${install_path}/cann/set_env.sh
```

## Compiling the Operator

Run the following commands in the repository root directory to compile the vector_add operator.

```bash
# Run the configuration command in the repository root directory. The commands are for reference only; for details, see the repository README.
cmake -S tests/st -B build -DNPU_ARCH=dav-3510
# Run the build command
cmake --build build --target vector_add
```

After the compilation, switch to `build/Samples/0_Introduction/vector_add`, the directory of the executable file, where you can see the operator executable file vector_add:

```bash
cd build/Samples/0_Introduction/vector_add
```

The artifact directory structure is as follows:

```text
build/Samples/0_Introduction/vector_add
├── vector_add                  # Operator executable file
├── CMakeFiles/                 # CMake intermediate artifacts
├── cmake_install.cmake         # CMake installation script
└── Makefile                    # Build script
```

## Running the Simulation Command

Run the following simulation command in the `build/Samples/0_Introduction/vector_add` directory.

```bash
npusim record ./vector_add -s Ascend950 -g
```

The execution log files of the simulation tool are in the `build/Samples/0_Introduction/vector_add/npusim_*/` directory, and the execution log file is `npusim.log`.

You can see the following sample output in the simulation tool log file:

```bash
Vector add completed successfully!
Parallel Simulation: All threads are joined.
```

## Viewing the Performance Pipeline

The simulation performance pipeline files are in the `build/Samples/0_Introduction/vector_add/npusim_*/report/results/<launch_id>_<kernel_name>_reports/core_*` directory of the project (for example `results/0000_vector_add_reports/core_0`). The pipeline file is:

```bash
trace_core0.json
```

Enter chrome://tracing in the Chrome browser and drag the generated instruction pipeline file (trace_core0.json) to the blank area to open it. For details about the parameters, see the "Simulation Result Analysis" section.
