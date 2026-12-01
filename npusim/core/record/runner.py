# -*- coding: utf-8 -*-
#!/usr/bin/env python3
# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Subprocess execution helpers for cannsim record."""

import os
import signal
import subprocess
import threading
from collections import deque
from dataclasses import dataclass
from time import sleep, time
from typing import Optional

from npusim.core.public.comm import print_error, print_info
from npusim.core.public.dashboard import Dashboard


@dataclass
class RunResult:
    """Structured USER_APP execution result."""

    success: bool
    dashboard: Optional[Dashboard] = None
    stderr_tail: str = ""
    interrupted: bool = False
    timed_out: bool = False
    returncode: Optional[int] = None


def _tail_log(log_path, max_lines=10):
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            return "".join(deque(f, maxlen=max_lines))
    except Exception:
        return ""


def _write_log_marker(tee_fp, tee_lock, message: str) -> None:
    """向 npusim.log 写入一行 ``[npusim]`` 标记，使日志自描述（超时配置/事件可追溯）。"""
    try:
        with tee_lock:
            tee_fp.write(f"[npusim] {message}\n")
            tee_fp.flush()
    except Exception:
        pass


def _group_alive(pgid) -> bool:
    """检查进程组内是否仍有可寻址进程。

    killpg(pgid, 0) 成功视为存活；EPERM（组内有进程但当前用户无权发信号）同样
    视为存活；其余 OSError（EINVAL 等，正常路径不可达）一律视为不存在，避免空
    转到宽限截止、掩盖真实错误。
    """
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _terminate_process_group(process, timeout=5.0):
    try:
        pgid = os.getpgid(process.pid)
    except ProcessLookupError:
        return
    except OSError:
        pgid = None

    if pgid is None:
        process.terminate()
    else:
        try:
            os.killpg(pgid, signal.SIGTERM)
        except ProcessLookupError:
            return

    # 宽限期内持续观察：组长退出不代表整个进程组已终止（issue #93），
    # 组内仍有存活进程时等待到宽限期截止，再对全组升级 SIGKILL。
    # 尚未被回收的僵尸组员也会被 killpg(0) 计为存活：其父进程要么已死（init/
    # subreaper 会立即回收，窗口毫秒级），要么仍在组内（随组一并 SIGKILL），
    # 最坏只是多等到宽限截止，不会挂起。
    # 宽限期内的 Ctrl-C 不等待剩余宽限、也不跳过强杀，而是立即升级 SIGKILL；
    # 超时/中断结果均由调用方上报，此处保证进程组必然被完整清理。
    deadline = time() + timeout
    try:
        while True:
            remaining = deadline - time()
            if remaining <= 0:
                break
            try:
                process.wait(timeout=remaining)
            except subprocess.TimeoutExpired:
                break
            if pgid is None or not _group_alive(pgid):
                return
            sleep(min(0.2, max(0.0, deadline - time())))
    except KeyboardInterrupt:
        pass

    if pgid is None:
        process.kill()
    else:
        try:
            os.killpg(pgid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except OSError:
            pass
    process.wait()


def run_user_app_with_dashboard(argv, env, cwd, log_path, title, timeout=0.0):
    """拉起 USER_APP 子进程，挂一个 :class:`Dashboard` 做实时监控与渲染。

    行为契约：

    - stdout/stderr tee 到 ``log_path``（npusim.log 保持完整且可追溯）。
    - 读线程每拿到一行日志，都喂给 Dashboard 做阶段识别 / user stdout 抓取。
    - Dashboard 自己起采样线程（0.5s 周期），在 TTY 下原地刷新面板，
      非 TTY 下走事件流 append + 30s 心跳。
    - 进程结束 / 异常中断时，先停 Dashboard 再关闭 tee 文件，确保最后一帧面板清零。
    - SIGINT: 清理整个 USER_APP 进程组，并通过 RunResult.interrupted 回传给调用方。
    - timeout > 0 时：主线程 ``wait(timeout)`` 到点即触发进程组终止
      （SIGTERM → 宽限 → SIGKILL），通过 RunResult.timed_out 回传；
      计时起点为子进程 Popen，仅覆盖仿真执行段。

    Returns:
        :class:`RunResult`，包含 success / interrupted / timed_out / returncode /
        dashboard / stderr_tail，辅助上层打印 summary。
    """
    start_time = time()
    effective_timeout = float(timeout) if timeout and timeout > 0 else 0.0

    try:
        tee_fp = open(log_path, "w", encoding="utf-8")
    except Exception as e:
        print_error(f"Failed to open log file {log_path}: {e}")
        return RunResult(success=False, stderr_tail=str(e))

    try:
        process = subprocess.Popen(
            argv,
            shell=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            cwd=cwd,
            bufsize=1,  # 行缓冲，让读线程尽快拿到每一行
            # 创建新会话，使子进程成为会话Leader，PGID=PID，便于 ProcessMonitor 追踪整个进程树
            start_new_session=True,
        )
    except Exception as e:
        tee_fp.close()
        print_error(f"Failed to spawn subprocess: {e}")
        return RunResult(success=False, stderr_tail=str(e))

    tee_lock = threading.Lock()

    if effective_timeout > 0:
        _write_log_marker(tee_fp, tee_lock, f"timeout limit: {effective_timeout:.1f}s")

    dashboard = Dashboard(
        pid=process.pid,
        log_path=log_path,
        title=title,
        start_time=start_time,
        process_alive_cb=lambda: process.poll() is None,
        timeout=effective_timeout,
    )

    def read_output(pipe):
        """从子进程 pipe 读行：tee 到 log 文件 + 投递给 dashboard 做语义识别。"""
        try:
            for line in iter(pipe.readline, ""):
                semantic_line = line.rstrip("\r\n")
                with tee_lock:
                    tee_fp.write(line)
                    tee_fp.flush()
                if semantic_line:
                    dashboard.feed_log_line(semantic_line)
        except Exception as e:
            print_error(f"Error reading subprocess output: {e}")
        finally:
            pipe.close()

    stdout_thread = threading.Thread(target=read_output, args=(process.stdout,), daemon=True)
    stderr_thread = threading.Thread(target=read_output, args=(process.stderr,), daemon=True)
    stdout_thread.start()
    stderr_thread.start()

    dashboard.start()

    interrupted = False
    timed_out = False
    try:
        if effective_timeout > 0:
            process.wait(timeout=effective_timeout)
        else:
            process.wait()
    except subprocess.TimeoutExpired:
        timed_out = True
        # 先落标记再 kill：保证 npusim.log 里能看到超时事件与配置，便于事后排查
        _write_log_marker(
            tee_fp,
            tee_lock,
            f"TIMEOUT after {effective_timeout:.1f}s: terminating simulation process group",
        )
        try:
            _terminate_process_group(process)
        except KeyboardInterrupt:
            # 宽限期内的 Ctrl-C：进程组已在终止流程中，超时结果优先上报
            pass
        dashboard.notify_timeout()
    except KeyboardInterrupt:
        # 透传给上层；上层 record() 负责做 graceful archive 和事件汇总
        interrupted = True
        _terminate_process_group(process)
    finally:
        stdout_thread.join(timeout=2.0)
        stderr_thread.join(timeout=2.0)
        dashboard.stop()
        try:
            tee_fp.close()
        except Exception:
            pass

    # 超时/中断触发的终止即使退出码为 0 也判失败：仿真没有跑完它的任务
    success = process.returncode == 0 and not timed_out and not interrupted
    # 失败时截取最后 10 行作为 stderr_tail，便于在 summary 里帮用户定位错误。
    stderr_tail = _tail_log(log_path) if not success else ""

    elapsed = time() - start_time
    if timed_out:
        print_error(f"Simulation TIMEOUT after {elapsed:.2f}s (limit {effective_timeout:.1f}s)")
    elif interrupted:
        print_error(f"USER_APP interrupted after {elapsed:.2f}s")
    elif success:
        print_info(f"USER_APP executed successfully in {elapsed:.2f}s")
    else:
        print_error(f"USER_APP failed after {elapsed:.2f}s (exit={process.returncode})")

    return RunResult(
        success=success,
        dashboard=dashboard,
        stderr_tail=stderr_tail,
        interrupted=interrupted,
        timed_out=timed_out,
        returncode=process.returncode,
    )
