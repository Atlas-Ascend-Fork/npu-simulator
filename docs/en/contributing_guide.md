# Contribution Guidelines

We welcome developers to try this project and contribute. Before contributing, read the community [Code of Conduct](https://gitcode.com/cann/community/blob/master/contributor/code-of-conduct.md) and complete the agreement signing as instructed in the [CLA Usage Guide](https://gitcode.com/cann/infrastructure/blob/master/docs/cla/cla使用指南.md).

For the complete contribution workflow, environment setup, CI gates, and merge instructions, refer to the [Contribution Guidelines](../../CONTRIBUTING_en.md) in the root directory. This document serves only as a scenario index.

## Contribution Scenarios

- **Contributing new features**: create a `Requirement|需求/特性` issue to describe the background, value, and design solution, and develop and submit a PR after the issue solution discussion confirms it. For details, see [Contributing new features](../../CONTRIBUTING_en.md#1-contributing-new-features).
- **Bug fixing**: create a `Bug-Report|缺陷反馈` issue to describe the problem, and claim it by entering `/assign` or `/assign @yourself` in the comment box before fixing it. For details, see [Submit Issue/Handle Issue Tasks](https://gitcode.com/cann/community#提交issue处理issue任务).
- **Correcting documentation errors**: create a `Documentation|文档反馈` issue to point out documentation problems and claim them for correction.
- **Helping resolve issues raised by others**: comment in the issue to exchange ideas; if code changes are required, claim it with `/assign` and track it until it is solved.

## Before Submitting a PR

1. Fill in the business background, purpose, solution, tests, and compatibility as required by the [PR template](../../.gitcode/PULL_REQUEST_TEMPLATE.md).
2. For changes that are not simple bug fixes (new features, new APIs, new configuration parameters, or modified code flows), discuss them in an issue first to prevent the code from being rejected.
3. If you are not sure whether a change is a simple bug fix, submit an issue for discussion first.

## Local Verification

For code standards, self-verification commands, and failure troubleshooting, see the [Code Standards and Local Verification Guide](./development_guide.md). The minimum verification commands are:

```bash
ruff check npusim/ tests/
ruff format --check --diff npusim/ tests/
python -m pytest tests/ -v --tb=short
bash .gitcode/scripts/py37_compat.sh 3.7
```

CI gates are triggered by the PR comment `compile` or `/compile`; after the gates pass, a Committer reviews the PR and adds the `/lgtm` label, and a Maintainer adds the `/approve` label before the merge.
