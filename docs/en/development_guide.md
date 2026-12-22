# NPUSim Code Standards and Local Verification Guide

This document describes the code standards, pre-submission checks, and local verification commands of this repository, for contributors to refer to when preparing PRs.

## 1. Code Standards

This repository is a pure Python tool repository. Code standards are uniformly enforced by `ruff`, and the configuration is in `pyproject.toml` in the root directory.

### 1. Style Constraints

| Item | Value | Description |
| --- | --- | --- |
| Line length | 120 | `line-length = 120` |
| Target version | Python 3.7 | `target-version = "py37"` |
| Lint rules | F + E9 | F (pyflakes) and E9 (syntax errors) |

### 2. Python 3.7 Compatibility (Important)

`setup.py` declares `python_requires=">=3.7"`, and the code must be compatible with Python 3.7. The following forms are **prohibited**:

- The walrus operator `:=` (3.8)
- `match` statements (3.10)
- Direct evaluation of built-in generic annotations such as `list[int]` and `dict[str, int]` (3.9), unless the top of the module has `from __future__ import annotations`.
- `str.removesuffix` / `str.removeprefix` (3.9)
- Direct evaluation of PEP 604 union type `X | Y` annotations (3.10); even if delayed annotations pass static checks, the compatibility of runtime annotation parsing must still be considered.

In CI, this is checked specifically by `.gitcode/scripts/py37_compat.sh`. You can run it locally:

```bash
bash .gitcode/scripts/py37_compat.sh 3.7
```

### 3. Spelling (codespell)

`codespell` uses a whitelist of domain terms such as CANN/ascend; the current configuration excludes Python, Markdown, and other files, so passing this check is not proof that all code and documentation are spelled correctly. To reproduce the configuration locally:

```bash
pip install codespell
codespell -L CANN,cann,NNAL,nnal,ASCEND,ascend,EnQue,CopyIn,ArchType,AND,ND,tbe,copyin,alog,wIh,dout,outWeight \
  --skip "*.py,*.cpp,*.hpp,*.c,*.h,*.md"
```

## 2. Pre-Submission Checks (pre-commit)

This repository automatically runs the following hooks at commit time through `pre-commit`:

| Hook | Purpose |
| --- | --- |
| trailing-whitespace | Removes trailing whitespace |
| end-of-file-fixer | Adds a trailing newline at the end of files |
| check-yaml | YAML syntax check |
| check-added-large-files | Prevents large files from being committed |
| check-merge-conflict | Prevents conflict markers from being merged |
| detect-private-key | Detects private keys |
| check-json | JSON syntax check |
| clang-format | C/C++/asc formatting (reserved; this repository has no such source code) |
| ruff-check | Python lint (`--fix`) |
| ruff-format | Python formatting (`--check --diff`) |
| codespell | Spelling check |
| oat-check | OAT open-source compliance check |

Install and enable:

```bash
pip install pre-commit
pre-commit install
```

After that, every `git commit` automatically runs the preceding checks. If you find formatting problems after committing, run the following manually:

```bash
pre-commit run --all-files
```

## 3. Local Verification Commands

Before submitting a PR, it is recommended that you run the following checks completely locally:

### 1. Installing Dependencies

Python 3.11 is recommended for development tools; install them in an independent virtual environment to prevent scripts from affecting the system Python when installing tools automatically. The running code is still checked for Python 3.7 compatibility, and the tool environment does not equal the supported running scope.

```bash
python3.11 -m venv .venv
source .venv/bin/activate  # Linux / macOS; on Windows, use .venv\Scripts\activate
python -m pip install -e .
python -m pip install -r tests/requirements.txt
python -m pip install ruff==0.14.14 "pre-commit>=4.0.0" vermin
```

The core functions of NPUSim are implemented based on the Python standard library, with zero external runtime dependencies. Test dependencies are in `tests/requirements.txt`; the ruff version is consistent with `.pre-commit-config.yaml`, and later upgrades must be documented together.

Run the basic tests that do not depend on NPUs, CANN, or internal accounts first:

```bash
python -m pytest tests/test_core/test_prof_demo.py -v
```

These cases use synthetic data and temporary SQLite DBs. Real collection/simulation verification requires you to additionally prepare CANN and a matching version of cannsim_helper, following the [Quick Start](quick_start/quick_start.md); passing the basic UTs does not mean that the real hardware pipeline has been verified.

### 2. Lint (ruff)

```bash
ruff check npusim/ tests/
```

### 3. Format Check (ruff format)

```bash
ruff format --check --diff npusim/ tests/
```

### 4. Unit Tests (pytest)

```bash
python -m pytest tests/ -v --tb=short --cov=npusim --cov-report=term
```

### 5. Python 3.7 Compatibility Check

```bash
bash .gitcode/scripts/py37_compat.sh 3.7
```

### 6. Open-Source Compliance Check (OAT)

```bash
pre-commit run oat-check
```

The OAT hook comes from the remote compliance repository (`HiAgent/compliance`). The first run of pre-commit automatically clones that repository and installs OAT in the hook virtual environment, which requires network access. OAT generates a scan report. The basic checks do not require an internal account, but you must have network access to public dependency sources.

### 7. Verification Records

Record the Python/tool versions, actual commands, pass/fail/skip counts, and reasons for unverified items in the PR. For template/documentation-only changes, at least verify the front matter, links, referenced code entries, and commands; after merging into the default branch, maintainers must also verify the actual template pre-fill on the GitCode creation page. Do not replace platform acceptance with static checks.

## 4. Failure Troubleshooting

- **ruff reports unused imports/variables**: delete them or confirm whether they are needed; these are F rules.
- **ruff-format reports a diff**: run `ruff format npusim/ tests/` to format in place, and submit again.
- **pytest fails**: check the `-v` output to locate the specific case, and distinguish implementation errors, missing dependencies, and environment restrictions; `skip` means not executed and must not be regarded as passed or simply classified as flaky.
- **py37_compat fails**: switch to 3.7-compatible syntax/APIs; delayed annotations only affect annotation evaluation and cannot fix incompatibility with newer syntax or standard library APIs.
- **macOS temporary directory path assertion failure**: `test_report_backends.py::ReportBackendTests::test_record_db_directory_is_the_only_report_input` uses `/tmp` to construct the expected path, but the actual path may resolve to `/private/tmp`; if this difference occurs, record it as an environment-related failure and submit an issue. Do not mark the case as passed, and do not hide the failure by skipping it.
- **OAT / pre-commit fails to start**: check the current virtual environment, network, and tool installation; failed installation or unexecuted scans must be marked as unverified and must not be recorded as passed.

## 5. Coding Style Conventions

- New code should reuse existing utility functions in `npusim.core` / `npusim.prof_demo` first, instead of reinventing the wheel.
- Keep logs and error messages consistent with the existing modules.
- Documentation is written in Chinese (except code identifiers and terms).
- Commit messages use the `<type>: <description>` format, for example `docs: *improve the contribution guidelines*` and `fix: *fix report generation*`; select the type based on the change, such as docs/chore/fix/feat/test.

---

**File location**: `docs/en/development_guide.md`
