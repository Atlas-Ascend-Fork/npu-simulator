# 环境安装

本项目提供多种搭建昇腾环境的方式，请按需选择。

| 安装方式 | 使用说明 | 使用场景 |
| --- | --- | --- |
| Web IDE | 一站式开发平台，提供可直接运行的昇腾环境，无需手动安装。当前提供单机算力，**默认安装最新商用发布版的CANN软件包**。 | 适用于没有服务器设备的开发者。 |
| 手动安装 | 按照[方式2：手动安装](#方式2手动安装)准备环境。 | 适用于已有服务器、希望手动安装CANN软件包的开发者。 |

## 方式1：Web IDE 环境

对于无昇腾设备的开发者，可直接使用Web IDE开发平台，即“**CANN一站式开发平台**”，该平台为您提供在线可直接运行的昇腾环境，环境中已安装必备的驱动固件、软件包和依赖，无需手动安装。

> **说明**：环境默认安装最新商发版CANN包，源码下载时注意与软件配套。更多关于开发平台的介绍请参考[CANNLab指导](https://gitcode.com/org/cann/cannlab/docs)。

1. 进入开源项目，单击“`CANNLab`”按钮，若未注册或认证，请根据页面提示进行注册和认证。

   <img src="../figures/cloudIDE.png" alt="CANNLab"  width="750px" height="90px">

2. 根据页面提示创建环境并配置规格，启动云开发环境后，单击“`连接`”进入一站式开发平台，开源项目的源码资源默认在`/mnt/workspace`目录下。

   <img src="../figures/webIDE.png" alt="云平台"  width="1000px" height="150px">

环境部署完成后，请继续以下步骤：

**编译并安装 NPUSim**

   Web IDE 环境已预装 CANN（含 NPUSim）。如需使用本仓库最新代码，请编译 whl 并覆盖安装：

   ```bash
   # 载入 CANN 环境变量，实际生效的 Python 目录由 ASCEND_TOOLKIT_HOME 给出
   source /usr/local/Ascend/ascend-toolkit/set_env.sh
   bash ./clear.sh && bash ./build_wheel.sh
   pip3 install dist/*.whl --upgrade -t "${ASCEND_TOOLKIT_HOME}/python/site-packages/"
   ```

   `Successfully installed` 仅表示 wheel 写入成功，不代表已生效，请按[验证安装](#验证安装)逐项确认。

## 方式2：手动安装

### 软件安装

**安装 CANN 软件包**

请单击[下载链接](https://ascend.devcloud.huaweicloud.com/artifactory/cann-run-mirror/software/master/)，选择最新时间版本，并根据产品型号和环境架构下载对应包。安装命令如下，更多指导参考《[CANN 软件安装指南](https://www.hiascend.com/document/redirect/CannCommunityInstWizard)》。

1. 安装 CANN toolkit 软件包

   ```bash
   # 确保安装包具有可执行权限
   chmod +x Ascend-cann-toolkit_${cann_version}_linux-${arch}.run
   # 安装命令
   ./Ascend-cann-toolkit_${cann_version}_linux-${arch}.run --install --install-path=${install_path}
   ```

2. 安装 CANN ops 软件包（可选）

   如果算子运行依赖，可选择安装 ops 软件包。

   ```bash
   # 确保安装包具有可执行权限
   chmod +x Ascend-cann-${soc_name}-ops_${cann_version}_linux-${arch}.run
   # 安装命令
   ./Ascend-cann-${soc_name}-ops_${cann_version}_linux-${arch}.run --install --install-path=${install_path}
   ```

   - \$\{cann\_version\}：表示 CANN 软件包的版本号。
   - \$\{arch\}：表示 CPU 架构，如 aarch64、x86_64。
   - \$\{soc\_name\}：表示 ops 安装包文件名中的芯片代号，例如 Ascend 950 系列使用 `950`。
   - \$\{install\_path\}：表示指定安装路径，ops 包需与 toolkit 包安装在相同路径，root 用户默认安装在 `/usr/local/Ascend` 目录。

环境部署完成后，请继续以下步骤：

**编译并安装 NPUSim**

   CANN 包中已自带 NPUSim，如需使用本仓库最新代码，请编译 whl 并覆盖安装：

   ```bash
   # 载入 CANN 环境变量，实际生效的 Python 目录由 ASCEND_TOOLKIT_HOME 给出
   source ${install_path}/ascend-toolkit/set_env.sh
   # 进入项目根目录编译
   bash ./clear.sh && bash ./build_wheel.sh
   # 覆盖安装到 CANN 实际的 Python 目录（即覆盖 CANN 自带的 NPUSim）
   pip3 install dist/*.whl --upgrade -t "${ASCEND_TOOLKIT_HOME}/python/site-packages/"
   ```

   - \$\{install\_path\}：与 CANN 安装路径一致，root 用户默认为 `/usr/local/Ascend`。
   - CANN 8.x 起采用分层安装布局，实际生效的 Python 目录由 `ASCEND_TOOLKIT_HOME` 指向：CANN 9.x 为 `${install_path}/cann-<版本>/python/site-packages`，旧布局为 `${install_path}/ascend-toolkit/latest/python/site-packages`。请勿硬编码 `${install_path}/python/site-packages`，该目录不在 CANN 的 `PYTHONPATH` 中，安装到该目录不会覆盖实际生效的 NPUSim。
   - 安装完成后请按[验证安装](#验证安装)逐项确认。

## 验证安装

`Successfully installed` 仅表示 wheel 写入成功，不代表已生效。安装后请逐项确认：

```bash
# 1) 包位置与版本：路径应位于 ${ASCEND_TOOLKIT_HOME}/python/site-packages 下，版本应与本次 whl 一致
python3 -c "import npusim, npusim.version as v; print(npusim.__file__); print(v.VERSION)"

# 2) 命令行入口来源与解析结果
which -a npusim && readlink -f "$(command -v npusim)"

# 3) 可执行性
npusim --help
```

- 第 1 步打印的路径若不在本次安装目录下，说明 `-t` 目标目录与 CANN 实际布局不符，请改用 `${ASCEND_TOOLKIT_HOME}/python/site-packages` 重新安装。
- 第 2 步若 `which -a npusim` 的首项不是本次安装的入口（CANN 自带的 `bin/npusim` 可能优先命中），请使用 pip 写入的命令行入口，或将其目录前置到 PATH：

  ```bash
  "${ASCEND_TOOLKIT_HOME}/python/site-packages/bin/npusim" --help
  export PATH="${ASCEND_TOOLKIT_HOME}/python/site-packages/bin:$PATH"
  ```

## 安装 Python 依赖

使用 `pip3 install -t`（目标目录）方式安装 NPUSim whl 时，NPUSim 核心功能（仿真数据采集与基于 `prof_demo` 的性能报告生成）完全基于 Python 标准库实现，**零外部第三方依赖**，无需安装第三方 Python 库即可直接运行。

> 说明：如需运行仓库内置的某些性能测试样例造数脚本（如 `tests/st/` 部分用例），可按需安装 `numpy` 进行输入数据生成：
> ```bash
> pip3 install "numpy>=1.21"
> ```
