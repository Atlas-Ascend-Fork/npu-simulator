<h1 align="center">NPUSim</h1>

<div align="center">

English | [简体中文](./README.md)

<p><b><span style="font-size:24px;">Ascend NPU Debugging and Tuning Simulation Tool</span></b></p>
</div>

## ️ ℹ️ Introduction

NPUSim (NPU Simulator in full) is a SoC-level chip simulation tool designed for operator development scenarios. It analyzes the accuracy and performance data (such as instruction execution) of AI tasks running on the AI simulator at each stage. This tool helps you perform in-depth performance tuning, enabling you to obtain verification results and performance feedback nearly identical to those of a real chip even when the chip is unavailable or chip resources are scarce.

## ⚙️ Features

This tool maintains binary compatibility with on-board execution (the same kernel can run on both the simulator and AI processors). Its main purposes are as follows:

Accuracy simulation: outputs bit-level accuracy results to help you verify operator accuracy.<br>
Performance simulation: outputs instruction pipeline diagrams to help you locate operator performance bottlenecks.

## ⚡️ Environment Preparation

Before setting up the environment, confirm that the hardware is within the support scope of this tool.

* CPU architectures supported by the running environment: aarch64 and x86_64.
* Ascend AI processors supported for simulation: Ascend 950 series.

Follow the [Quick Installation Guide](./docs/en/quick_start/quick_install.md) to prepare the environment.

## ⬇️ Source Code Download

```bash
git clone https://gitcode.com/cann/npu-simulator.git
cd npu-simulator
```

To contribute, fork this repository to your personal account first, then clone from the fork and submit a PR. For details, see the [Contribution Guidelines](#-contribution-guidelines).

## 🔍 Directory Structure

The key directory structure is as follows:

```text
├── docs/                                          # Project documentation directory
│   ├── en/                                        # English documentation (quick start, user guides, typical cases, and more)
│   └── zh/                                        # Chinese documentation (quick start, user guides, typical cases, and more)
├── npusim/                                        # Main directory of the NPUSim core source code
│   ├── core/                                      # Core implementation logic
│   │   ├── public/                                # Common base modules and hardware information definitions
│   │   ├── record/                                # Simulation execution recording and task orchestration
│   │   └── report/                                # Performance analysis report scheduling and data restructuring
│   ├── exclude_instr.toml                         # Default instruction exclusion/filtering configuration
│   ├── main.py                                    # Command-line entry script
│   ├── prof_demo/                                 # Simulation JSON report submodule
│   │   ├── analysis/                              # Metric analysis (IPC, pipeline utilization, and more)
│   │   ├── reports/                               # Chrome Tracing, Summary, and VF reports
│   │   ├── cli.py                                 # Report command-line entry
│   │   └── schema.sql                             # Memory analysis database schema
│   └── version.py                                 # Version number definition
├── .gitcode/                                      # GitCode workflows, templates, and CI helper scripts
│   └── scripts/                                   # Security scanning, dependency audit, and CI compatibility scripts
├── tests/                                         # Automated test cases
│   ├── st/                                        # End-to-end operator simulation test samples (MatMul, VectorAdd, and more)
│   └── test_core/                                 # Core module unit tests (covering public, record, report, and prof_demo)
├── tools/                                         # Auxiliary verification and analysis tool scripts
├── build_wheel.sh                                 # Project build and packaging script
├── clear.sh                                       # Build cleanup script
├── pyproject.toml                                 # Project and code quality tool configuration
├── setup.py                                       # Python package build and installation configuration
├── CONTRIBUTING.md                                # Contribution guidelines (Chinese)
├── CONTRIBUTING_en.md                             # Contribution guidelines (English)
├── SECURITY.md                                    # Security statement (Chinese)
├── SECURITY_en.md                                 # Security statement (English)
├── README.md                                      # Project description document (Chinese)
└── README_en.md                                   # Project description document (English)
```

## Build and Installation

> NPUSim has been released with the CANN commercial package and is ready to use once CANN is installed. To use the latest code of this repository, build and overwrite the installation as follows.

For detailed installation procedures, see the [Quick Installation Guide](./docs/en/quick_start/quick_install.md). The following briefly describes two common scenarios.

### Method 1: CANN Package Pre-Installed Environment (Web IDE / CANN Already Installed)

One-stop development platforms such as Web IDE have CANN (including NPUSim) pre-installed. To replace it with the latest code of this repository:

```bash
# Load the CANN environment variables. The effective Python directory is given by ASCEND_TOOLKIT_HOME.
source /usr/local/Ascend/ascend-toolkit/set_env.sh
bash ./clear.sh && bash ./build_wheel.sh
pip3 install dist/*.whl --upgrade -t "${ASCEND_TOOLKIT_HOME}/python/site-packages/"
```

### Method 2: Build and Installation from Source Code

This method applies if you use your own server and need to install CANN manually. Download and install the [CANN toolkit package](https://ascend.devcloud.huaweicloud.com/artifactory/cann-run-mirror/software/master/) first (install the ops package as needed). For installation instructions, refer to the [CANN Software Installation Guide](https://www.hiascend.com/en-sg/document/detail/en/CANNCommunityEdition/latest/softwareinst/instg/instg_0000.html?OS=openEuler&InstallType=netyum).

After CANN is installed, build npusim and overwrite the installation:

```bash
# ${install_path} is the CANN installation directory, /usr/local/Ascend by default for the root user
source ${install_path}/ascend-toolkit/set_env.sh
bash ./clear.sh && bash ./build_wheel.sh
pip3 install dist/*.whl --upgrade -t "${ASCEND_TOOLKIT_HOME}/python/site-packages/"
```

Run the preceding build and installation commands in the root directory of the `npu-simulator` repository.

In the commands, `${install_path}` indicates the CANN installation directory, which defaults to `/usr/local/Ascend` for the root user.

Since CANN 8.x, a layered installation layout has been adopted, and the effective Python directory is the one pointed to by `ASCEND_TOOLKIT_HOME`: for CANN 9.x, it is `${install_path}/cann-<*version*>/python/site-packages`; for the legacy layout, it is `${install_path}/ascend-toolkit/latest/python/site-packages`. Do not hardcode `${install_path}/python/site-packages`. That directory is not in the CANN `PYTHONPATH`, and installing to it does not overwrite the effective NPUSim.

### Verifying the Installation

`Successfully installed` only indicates that the wheel has been written successfully. It does not mean that the installation has taken effect. After installation, confirm the following items one by one:

```bash
# 1) Package location and version: the path should be under ${ASCEND_TOOLKIT_HOME}/python/site-packages, and the version should match the whl of this installation
python3 -c "import npusim, npusim.version as v; print(npusim.__file__); print(v.VERSION)"

# 2) Source and resolution result of the command-line entry
which -a npusim && readlink -f "$(command -v npusim)"

# 3) Executability
npusim --help
```

- If the path printed in step 1 is not in the directory of this installation, the `-t` target directory does not match the actual CANN layout. Reinstall to `${ASCEND_TOOLKIT_HOME}/python/site-packages`.
- In step 2, if the first entry of `which -a npusim` is not the entry written by this installation (the `bin/npusim` bundled with CANN may take precedence), use the command-line entry written by pip, or prepend its directory to PATH:

  ```bash
  "${ASCEND_TOOLKIT_HOME}/python/site-packages/bin/npusim" --help
  export PATH="${ASCEND_TOOLKIT_HOME}/python/site-packages/bin:$PATH"
  ```

## 🚀 Quick Start

To quickly try the core features, see the [NPUSim Quick Start](./docs/en/quick_start/quick_start.md).

## 📘 User Guide

For detailed instructions on how to use the tool, see the [NPUSim User Guide](./docs/en/user_guide/01_user_guide.md).

## 💡 Typical Cases

NPUSim provides typical cases to help you understand and use the tool. For details, see the [NPUSim Typical Cases](./docs/en/best_practices/typical_cases.md).

## 🛠 Contribution Guidelines

To contribute to the project, see the [Contribution Guidelines](./CONTRIBUTING_en.md). Read the community code of conduct and sign the CLA before participating.

For code standards and local verification commands, see the [Code Standards and Local Verification Guide](./docs/en/development_guide.md).

## 🏷️ Affiliated SIG

This project belongs to the CANN community [tools SIG](https://gitcode.com/cann/community/blob/master/CANN/sigs/tools/README.md), which provides toolchain support for CANN development, debugging, and testing.

## ⚖️ Related Statements

🔹 [License Statement](./LICENSE) (Apache-2.0)
🔹 [Security Statement](./SECURITY_en.md)

## 💬 Feedback

- Issue feedback: submit issues through GitCode [Issues](https://gitcode.com/cann/npu-simulator/issues).
- Community interaction: join exchanges through GitCode [discussions](https://gitcode.com/org/cann/discussions).

## 🤝 Suggestions and Discussion

Thank you for every PR from the community. Contributions are welcome!
