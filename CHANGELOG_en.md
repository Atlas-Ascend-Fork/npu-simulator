# Changelog

This file records version changes, compatibility, and deprecations of NPUSim (npusim / cannsim).

## Unreleased

### Added

- `npusim record` now supports automatically stopping a simulation on timeout: `--timeout` specifies the maximum simulation duration (a plain number means seconds, or a number with the `s` suffix, for example `30s`; `0` means no limit, and this feature is disabled by default). On timeout, the entire simulation process group is automatically terminated (SIGTERM → 5s grace period → SIGKILL), and the artifacts produced so far are archived. You can also set the environment variable `NPUSIM_TIMEOUT`; the CLI takes precedence. A timeout exits as a normal failure (exit code `1`), and the terminal Summary and `npusim.log` clearly indicate the timeout cause with the TIMEOUT label. Both the classic record mode and the ktest mode (`record -c`) are supported.
