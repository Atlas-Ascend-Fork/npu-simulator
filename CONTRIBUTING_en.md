# Contribution Guidelines

We welcome developers to try this project and contribute. Before contributing, read the community [Code of Conduct](https://gitcode.com/cann/community/blob/master/contributor/code-of-conduct.md), complete the agreement signing as instructed in the [CLA Usage Guide](https://gitcode.com/cann/infrastructure/blob/master/docs/cla/cla使用指南.md), and refer to [cann-community](https://gitcode.com/cann/community) to familiarize yourself with the community contribution process.

This repository is the source code repository of NPUSim (an Ascend NPU debugging and tuning simulation tool) and belongs to the CANN community [tools SIG](https://gitcode.com/cann/community/blob/master/CANN/sigs/tools/README.md). This guide covers environment setup, various contribution scenarios, the full feature contribution workflow, CI gates, and the merge process.

## Contribution Scenarios

The main developer contribution scenarios are as follows:

- [Contributing new features](#1-contributing-new-features)
- [Bug fixing](#2-bug-fixing)
- [Correcting documentation errors](#3-correcting-documentation-errors)
- [Helping resolve issues raised by others](#4-helping-resolve-issues-raised-by-others)

---

## Preparation

### 1. Obtaining the Source Code

To contribute code, fork this repository to your personal account first, then clone from your personal fork and submit a PR:

```bash
# Copy the clone URL from your personal fork repository page
git clone <your_fork_repo_url>
cd npu-simulator
git remote add upstream https://gitcode.com/cann/npu-simulator.git
```

Before development, create a feature branch based on the latest `master`, for example `feat/xxx`, `fix/xxx`, or `docs/xxx`.

### 2. Setting Up the Build and Running Environment

NPUSim depends on the CANN software package. The supported running environments are aarch64 and x86_64, and the Ascend AI processor supported for simulation is the Ascend 950 series. For environment preparation methods and complete steps, see the [Quick Installation Guide](./docs/en/quick_start/quick_install.md). The two common scenarios are as follows:

**Method 1: CANN Package Pre-Installed Environment (Web IDE / CANN Already Installed)**

```bash
# Load the CANN environment variables. The effective Python directory is given by ASCEND_TOOLKIT_HOME.
source /usr/local/Ascend/ascend-toolkit/set_env.sh
bash ./clear.sh && bash ./build_wheel.sh
pip3 install dist/*.whl --upgrade -t "${ASCEND_TOOLKIT_HOME}/python/site-packages/"
```

**Method 2: Build and Installation from Source Code**

Install the CANN toolkit as instructed in the [CANN Software Installation Guide](https://www.hiascend.com/en-sg/document/detail/en/CANNCommunityEdition/latest/softwareinst/instg/instg_0000.html?OS=openEuler&InstallType=netyum) first (install the ops package as needed), and then run the following commands in the repository root directory:

```bash
# ${install_path} is the CANN installation directory, /usr/local/Ascend by default for the root user
source ${install_path}/ascend-toolkit/set_env.sh
bash ./clear.sh && bash ./build_wheel.sh
pip3 install dist/*.whl --upgrade -t "${ASCEND_TOOLKIT_HOME}/python/site-packages/"
```

In the commands, `${install_path}` indicates the CANN installation directory, which defaults to `/usr/local/Ascend` for the root user. The effective Python directory is the one pointed to by `ASCEND_TOOLKIT_HOME` (for CANN 9.x, it is `${install_path}/cann-<*version*>/python/site-packages`). Do not hardcode `${install_path}/python/site-packages`: that directory is not in the CANN `PYTHONPATH`, and installing to it does not overwrite the effective NPUSim. After installation, confirm the items one by one as instructed in the "Verifying the Installation" section of the Quick Installation Guide (`python3 -c "import npusim; print(npusim.__file__)"` and `which -a npusim`). `Successfully installed` does not mean that the installation has taken effect.

### 3. Setting Up the Development and Self-Verification Environment

It is recommended that you install development tools in an independent virtual environment to avoid affecting the system Python:

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m pip install -r tests/requirements.txt
python -m pip install ruff==0.14.14 "pre-commit>=4.0.0" vermin
pre-commit install
```

After `pre-commit install`, every `git commit` automatically runs code standards and compliance checks. For complete tool descriptions, code standards, and failure troubleshooting, see the [Code Standards and Local Verification Guide](./docs/en/development_guide.md).

### 4. Notes Before Submitting a PR

1. When submitting a PR, fill in the business background, purpose, solution, tests, and compatibility information as required by the [PR template](./.gitcode/PULL_REQUEST_TEMPLATE.md).
2. If your changes involve a new feature, a new API, a new configuration parameter, or modifying the code flow (in other words, not a simple bug fix), be sure to discuss the solution in an issue first to prevent the code from being rejected.
3. If you are not sure whether your changes are a simple bug fix, submit an issue for discussion first.
4. Before submitting, confirm that you have signed the CLA and that the submission contains no keys, personal information, or unsanitized data.

---

## 1. Contributing New Features

If you want to add capabilities to NPUSim (for example, new command-line arguments, new analysis metrics or report fields, new instruction support, or extended simulation scenarios), you are welcome to share your ideas and design solutions in an issue. The complete contribution process is as follows.

### 1. Creating a Requirement Issue

Create a `Requirement|需求/特性` issue to describe the design solution of the new feature. The issue generally needs to contain the following:

- **Background**: current pain points or usage scenarios.
- **Value/Benefits**: benefits of the feature and target users.
- **Design solution**: function definition, inputs and outputs, involved modules and directories, and changes to external APIs or CLI arguments.
- **Compatibility impact**: impact on existing CLI arguments, report fields, the SQLite schema, and Python 3.7 support.

For specific steps, see the [Issue Operation Guide](https://gitcode.com/cann/community/blob/master/contributor/issue-operation.md).

### 2. Discussing the Solution

After a requirement issue is created, the Maintainers/Committers of this repository participate in the solution discussion in the issue and provide conclusions.

**Solution confirmation:** Determine the implementation scope and code placement based on the discussion conclusions. If the design needs to be adjusted during the discussion, synchronize the conclusion in the issue before modifying the code.

**Cross-project requirements:** If a requirement involves cross-repository APIs, community common capabilities, or technical roadmap adjustments, submit it to the corresponding SIG for discussion as needed. For meeting information, see the [CANN SIG list](https://gitcode.com/cann/community/blob/master/CANN/sigs/README.md).

### 3. Development and Local Verification

- New code should reuse existing utility functions in `npusim.core` and `npusim.prof_demo` first, instead of reinventing the wheel.
- Follow the existing module layering: core simulation logic resides in `npusim/core`, report and analysis logic resides in `npusim/prof_demo`, and the command-line entry resides in `npusim/main.py`.
- The code must be compatible with Python 3.7. Do not use newer syntax such as the walrus operator, `match` statements, or `str.removeprefix`. For details, see the [Code Standards and Local Verification Guide](./docs/en/development_guide.md#2-python-37-compatibility-important).
- Tests are divided into two layers: add UTs for pure logic and utility functions (`tests/test_core/` and `tests/test_prof/`); for changes involving the simulation pipeline, instruction execution, or report artifacts, add ST samples first (`tests/st/Samples`, including `main.asc`, `CMakeLists.txt`, and verification scripts) to ensure PreSmoke coverage.

**Common feature placements (self-check by change type):**

- New CLI argument: define the argument in `npusim/main.py` and implement it in `npusim/core/record/record.py`, and update the usage instructions in `docs/zh/` accordingly.
- New analysis metric/report field: update the report policies and database fields under `npusim/prof_demo`, and ensure that report artifacts are consistent with the usage documentation.
- New instruction support: check whether `npusim/exclude_instr.toml`, `npusim/core/public/soc_info.py`, and `npusim/core/public/typical_operator_times.py` need to be updated accordingly.
- New simulation scenario: add samples to `tests/st/Samples` and ensure that PreSmoke covers the end-to-end pipeline.

After development, run the following minimum verification locally (for complete commands, see [Appendix B](#b-local-verification-command-quick-reference)):

```bash
ruff check npusim/ tests/
ruff format --check --diff npusim/ tests/
python -m pytest tests/ -v --tb=short
bash .gitcode/scripts/py37_compat.sh 3.7
```

### 4. Submitting a PR

#### Deliverable Requirements

| Type | Requirements | References |
| --- | --- | --- |
| Code deliverable | Provide the feature implementation code, following the existing module layering and coding style | [Code standards](./docs/en/development_guide.md) |
| Test deliverable | Add UTs (`tests/test_core/` and `tests/test_prof/`) or ST samples (`tests/st/Samples`) based on the change type; changes to the simulation pipeline, instructions, or report artifacts require ST samples, and PreSmoke must pass | [tests/st/Samples](./tests/st/Samples) and [tests/](./tests/) |
| Documentation deliverable | When CLI arguments, configurations, report fields, or usage change, update `docs/zh/` or the `README.md` of the corresponding module; for pure internal refactoring, explain why no update is made | [docs/zh/](./docs/zh/) |
| Compatibility statement | Describe the compatibility impact on the Python version, CLI arguments, DB/schema, and report fields | [PR template](./.gitcode/PULL_REQUEST_TEMPLATE.md) |

#### Compliance Checks

- [ ] Whether the code complies with the `ruff` standards and Python 3.7 compatibility requirements of this repository.
- [ ] Whether the code can be built and packaged properly (`bash ./build_wheel.sh`).
- [ ] Whether tests have been added for new or modified behavior and pass.
- [ ] Whether the Markdown documentation syntax and links are correct.

#### Submission Specifications

- **Commit message**: Use the `<type>: <description>` format, for example `feat: *add the xxx metric*`, `fix: *fix report generation failure*`, and `docs: *improve the contribution guidelines*`.
- **PR submission**: Submit a PR to the `master` branch of `cann/npu-simulator`. Check that the PR title is clear and the description is standardized (specifying the change content and reason, and whether a related issue is associated).
- **Related issue**: Fill in "Related Issue" in the PR, and use `Related issue: #<*issue number*>` to explicitly associate the issue.

### 5. CI Gates

After a PR is created, enter `compile` or `/compile` in the PR comment box to trigger the open-source repository gates, and make changes based on the CI results. The current gates contain the following checks:

- **PreBuild**: builds images and prepares the pre-check environment.
- **CodeCheck**: static code checks (`pre-commit` hooks, including ruff, codespell, OAT, bandit, and pip-audit), build and packaging on x86_64/ubuntu24 and aarch64/ubuntu24, Python 3.7 compatibility checks, and security scanning.
- **UT**: full unit tests and coverage statistics under `tests/`.
- **PreSmoke**: x86 and ARM smoke tests (executed when the target branch is `master`).

If a codecheck result is a false positive, submit it to the Maintainers/Committers of this repository for confirmation before masking it. After the gates pass, @ the Committer in the associated issue. If a gate fails, locate the cause based on the failed task logs or artifact entries in the bot comments. After the fix, push to the same source branch, trigger the checks again as prompted by the bot, and confirm that the results correspond to the latest commit.

Gate and compliance statuses are reflected in PR labels: `ci-pipeline-passed` indicates that the latest gates pass, `cann-cla/yes` indicates that the CLA check passes, and `stat/needs-squash` indicates that the squash merge method must be used.

For details about the gate checks, see [Appendix A](#a-ci-gate-checks).

### 6. Committer Review

After the review, Committers provide review comments. Modify the code based on the comments and @ the Committer after completing the changes. After a new commit is added, check the gate results again.

### 7. Maintainer Merge

After the Committer review passes, the `/lgtm` label is added. The Maintainer performs the final review. After confirming that there are no problems, the Maintainer adds the `/approve` label to merge the PR.

**Merge method:** When the repository is labeled `stat/needs-squash`, use squash merge to keep the `master` commit history linear. Do not push directly to `master`.

**After the merge:** Delete the source branch, and confirm that the associated issue is closed (or automatically closed by the PR).

Before the merge, confirm the following:

- [ ] All gate checks pass, and the results correspond to the latest commit.
- [ ] The `/lgtm` from a Committer and the `/approve` from a Maintainer have been obtained.
- [ ] The PR is associated with the corresponding issue, and the solution discussion in the issue has reached a conclusion.

---

## 2. Bug Fixing

If you find a bug in this project and want to fix it, you are welcome to create an issue for feedback and tracking.

Follow the [Submit Issue/Handle Issue Tasks](https://gitcode.com/cann/community#提交issue处理issue任务) instructions to create a `Bug-Report|缺陷反馈` issue that describes the bug, and then enter `/assign` or `/assign @yourself` in the comment box to assign the issue to yourself.

After the fix is complete, submit a PR and associate the corresponding issue. If the bug fix involves code flow adjustments or behavior changes, tests and documentation must also be added.

---

## 3. Correcting Documentation Errors

If you find documentation errors in this project, you are welcome to create an issue for feedback and fix them.

Follow the [Submit Issue/Handle Issue Tasks](https://gitcode.com/cann/community#提交issue处理issue任务) instructions to create a `Documentation|文档反馈` issue that points out the documentation problem, and then enter `/assign` or `/assign @yourself` in the comment box to assign the issue to yourself to correct the documentation.

In the PR for documentation changes, describe the adjustments and verify that the relative links, commands, and code entries in the documentation actually exist.

---

## 4. Helping Resolve Issues Raised by Others

If you have a proper solution to a problem that another community member encounters, you are welcome to comment in the issue to exchange ideas, help solve the problem, and improve usability together.

If the issue requires code changes, enter `/assign` or `/assign @yourself` in the issue comment box to assign the issue to yourself and track the problem until it is solved.

---

## Appendix

### A. CI Gate Checks

The gates are orchestrated by `.gitcode/workflows/npu-simulator_action.yml` and can be triggered by the PR comment `compile` or `/compile`:

| Stage | Check Item | Description |
| --- | --- | --- |
| PreBuild | Image and pre-check | Prepare build images for each check task and complete the pre-checks |
| CodeCheck | codecheck | Run `pre-commit` static checks (ruff, ruff-format, codespell, OAT, bandit, pip-audit, and more) |
| CodeCheck | Build (x86_64 / aarch64) | Build the wheel package in the ubuntu24 environment for each architecture respectively |
| CodeCheck | py37_compat | Check whether the code is compatible with Python 3.7 |
| CodeCheck | scan | Security scanning (including key and sensitive information checks) |
| UT | UT_Test | Run all unit tests under `tests/` and generate a coverage report |
| PreSmoke | PreSmoke_x86 / PreSmoke_arm | Run end-to-end smoke tests when the target branch is `master` |

### B. Local Verification Command Quick Reference

```bash
# 1. Lint
ruff check npusim/ tests/

# 2. Format check
ruff format --check --diff npusim/ tests/

# 3. Unit tests (with coverage)
python -m pytest tests/ -v --tb=short --cov=npusim --cov-report=term

# 4. Python 3.7 compatibility check
bash .gitcode/scripts/py37_compat.sh 3.7

# 5. Pre-commit hooks (including the OAT open-source compliance check; requires network access)
pre-commit run --all-files

# 6. ST sample compilation (requires the toolkit and bisheng; set NPU_ARCH to dav-3510 or dav-2201)
cmake -S tests/st -B build/st-samples -DNPU_ARCH=dav-3510
cmake --build build/st-samples --target <*sample* target>

# 7. Key and sensitive information scanning
python3 .gitcode/scripts/secret_scan.py .

# 8. Build the wheel
bash ./clear.sh && bash ./build_wheel.sh
```

Note: `skip` means not executed and cannot be regarded as passed. Checks that cannot be executed (for example, real pipeline verification that requires a CANN environment, or OAT not run due to network restrictions) must be marked as unverified in the PR with the reason specified. Do not replace platform acceptance with static checks.

### C. PR Submission Self-Check List

- [ ] Read the contribution guidelines and signed the CLA as required by the community.
- [ ] Completed the issue solution discussion for the new feature and associated the corresponding issue.
- [ ] Added or updated tests, and recorded the actually executed commands, environment, and results in the PR.
- [ ] Updated the documentation accordingly when CLI arguments, configurations, or report fields change.
- [ ] Described the compatibility impact on Python 3.7, the CLI, the DB/schema, and report fields.
- [ ] Verified that the submission contains no keys, personal information, or unsanitized data.
- [ ] Handled or replied to review comments one by one; re-checked gate results after new commits.

### D. Related Resources

- Community code of conduct and issue/PR operation guides: [cann-community](https://gitcode.com/cann/community)
  - Code of conduct: [code-of-conduct.md](https://gitcode.com/cann/community/blob/master/contributor/code-of-conduct.md)
  - CLA signing: [CLA Usage Guide](https://gitcode.com/cann/infrastructure/blob/master/docs/cla/cla使用指南.md)
  - Community role definitions and promotion mechanism: [role-definition-and-promotion-mechanism.md](https://gitcode.com/cann/community/blob/master/governance/role-definition-and-promotion-mechanism.md)
- Community SIG information (for cross-project coordination): [CANN SIG list](https://gitcode.com/cann/community/blob/master/CANN/sigs/README.md)
- Code standards and local verification: [Code Standards and Local Verification Guide](./docs/en/development_guide.md)
- Environment preparation: [Quick Installation Guide](./docs/en/quick_start/quick_install.md)
- PR template: [PULL_REQUEST_TEMPLATE.md](./.gitcode/PULL_REQUEST_TEMPLATE.md)
