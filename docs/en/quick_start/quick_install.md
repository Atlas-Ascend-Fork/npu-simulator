# Environment Installation

## Environment Preparation

This project supports source code compilation. Before compiling the source code, ensure that CANN software (Ascend-cann-toolkit and Ascend-cann-ops) is already installed. If a running environment is required, the driver and firmware must also be installed.

Select an installation method as described below:

| Installation Method | Description | Usage Scenarios |
| :--- | :--- | :--- |
| Install using CANNLab | CANNLab is a ready-to-use cloud development environment for CANN community developers. It comes with a full set of development tools, including CANN software, NPU compute power, and WebIDE, and provides both browser and local IDE client access, supporting development activities in operator development, model training and tuning, and AI application development. | Suitable for developers without Ascend devices. |
| Install software packages manually | - | Suitable for developers with Ascend devices who want to manually install CANN packages or try the latest master branch capabilities. |

## Method 1: Installing with CANNLab

For developers without Ascend devices, directly use the CANNLab cloud development environment, that is, the "**CANN one-stop development platform**". This platform provides you with an online ready-to-run Ascend environment, with the required driver and firmware, software packages, and dependencies already installed, without manual installation.

> **Note**: the environment installs the latest commercial release of the CANN package by default. When downloading the source code, make sure it matches the software. For more information about the development platform, refer to the [CANNLab guide](https://gitcode.com/org/cann/cannlab/docs).

1. Go to the open-source project and click the `CANNLab` button. If you have not registered or completed verification, register and complete verification as prompted.

2. Create the environment and configure the specifications as prompted. After the cloud development environment starts, click "Connect" to enter the one-stop development platform.

After the environment is deployed, continue with the following steps:

**Build and Install NPUSim**

   The CANNLab environment has CANN (including NPUSim) pre-installed. To use the latest code of this repository, build the whl and overwrite the installation:

   ```bash
   # Load the CANN environment variables. The effective Python directory is given by ASCEND_TOOLKIT_HOME.
   source /usr/local/Ascend/ascend-toolkit/set_env.sh
   bash ./clear.sh && bash ./build_wheel.sh
   pip3 install dist/*.whl --upgrade -t "${ASCEND_TOOLKIT_HOME}/python/site-packages/"
   ```

   `Successfully installed` only indicates that the wheel has been written successfully. It does not mean that the installation has taken effect. Confirm the items one by one as instructed in [Verifying the Installation](#verifying-the-installation).

## Method 2: Manual Installation

### Software Installation

**Installing the CANN Software Package**

Click the [download link](https://ascend.devcloud.huaweicloud.com/artifactory/cann-run-mirror/software/master/), select the latest version, and download the package matching your product model and environment architecture. The installation commands are as follows. For more instructions, refer to the [CANN Software Installation Guide](https://www.hiascend.com/en-sg/document/detail/en/CANNCommunityEdition/latest/softwareinst/instg/instg_0000.html?OS=openEuler&InstallType=netyum).

1. Install the CANN toolkit package.

   ```bash
   # Ensure that the package has executable permission
   chmod +x Ascend-cann-toolkit_${cann_version}_linux-${arch}.run
   # Installation command
   ./Ascend-cann-toolkit_${cann_version}_linux-${arch}.run --install --install-path=${install_path}
   ```

2. Install the CANN ops package (optional).

   If your operator running depends on it, you can choose to install the ops package.

   ```bash
   # Ensure that the package has executable permission
   chmod +x Ascend-cann-${soc_name}-ops_${cann_version}_linux-${arch}.run
   # Installation command
   ./Ascend-cann-${soc_name}-ops_${cann_version}_linux-${arch}.run --install --install-path=${install_path}
   ```

   - \$\{cann\_version\}: indicates the version number of the CANN software package.
   - \$\{arch\}: indicates the CPU architecture, such as aarch64 and x86_64.
   - \$\{soc\_name\}: indicates the chip code in the ops package filename, for example `950` for the Ascend 950 series.
   - \$\{install\_path\}: indicates the specified installation path. The ops package must be installed in the same path as the toolkit package, and the root user installs it in the `/usr/local/Ascend` directory by default.

After the environment is deployed, continue with the following steps:

**Build and Install NPUSim**

   The CANN package already includes NPUSim. To use the latest code of this repository, build the whl and overwrite the installation:

   ```bash
   # Load the CANN environment variables. The effective Python directory is given by ASCEND_TOOLKIT_HOME.
   source ${install_path}/ascend-toolkit/set_env.sh
   # Build in the project root directory
   bash ./clear.sh && bash ./build_wheel.sh
   # Overwrite-install into the actual CANN Python directory (overwriting the NPUSim bundled with CANN)
   pip3 install dist/*.whl --upgrade -t "${ASCEND_TOOLKIT_HOME}/python/site-packages/"
   ```

   - \$\{install\_path\}: the same as the CANN installation path, `/usr/local/Ascend` by default for the root user.
   - Since CANN 8.x, a layered installation layout has been adopted, and the effective Python directory is the one pointed to by `ASCEND_TOOLKIT_HOME`: for CANN 9.x, it is `${install_path}/cann-<*version*>/python/site-packages`; for the legacy layout, it is `${install_path}/ascend-toolkit/latest/python/site-packages`. Do not hardcode `${install_path}/python/site-packages`. That directory is not in the CANN `PYTHONPATH`, and installing to it does not overwrite the effective NPUSim.
   - After installation, confirm the items one by one as instructed in [Verifying the Installation](#verifying-the-installation).

## Verifying the Installation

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

## Installing Python Dependencies

When the NPUSim whl is installed with `pip3 install -t` (target directory), the core functions of NPUSim (simulation data collection and `prof_demo`-based performance report generation) are implemented entirely with the Python standard library and have **zero external third-party dependencies**, so no third-party Python library is required to run them.

> Note: to run some of the built-in performance test sample data generation scripts (for example, some cases in `tests/st/`), install `numpy` as needed for input data generation:
>
> ```bash
> pip3 install "numpy>=1.21"
> ```
