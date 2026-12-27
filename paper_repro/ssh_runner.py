"""SSH remote execution and file sync helper using native OpenSSH (no extra deps required)."""

from __future__ import annotations

import re
import sys
import inspect
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .schemas import SSHConfig


@dataclass
class CommandResult:
    returncode: int
    stdout: str
    stderr: str
    command: str


class SSHRunner:
    """Runs commands and syncs files on a remote GPU host via OpenSSH."""

    def __init__(self, cfg: SSHConfig) -> None:
        self.cfg = cfg

    def _base_ssh_args(self, timeout_sec: int = 15) -> list[str]:
        host, user = self.cfg.host, self.cfg.user
        if (
            host.startswith("-")
            or user.startswith("-")
            or not re.fullmatch(r"[A-Za-z0-9_.:-]+", host)
            or not re.fullmatch(r"[A-Za-z0-9_.:@-]*", user)
        ):
            raise ValueError("SSH 主机或用户格式无效")
        args = [
            "ssh",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o", "ForwardAgent=no", "-o", "ClearAllForwardings=yes",
            "-o",
            f"ConnectTimeout={timeout_sec}",
            "-o",
            "BatchMode=yes",
        ]
        if self.cfg.port is not None:
            args.extend(["-p", str(self.cfg.port)])
        if self.cfg.key_path:
            args.extend(["-i", self.cfg.key_path])
        args.append(f"{user}@{host}" if user else host)
        return args

    def run(
        self,
        remote_cmd: str,
        timeout_sec: int = 600,
        on_line: Callable[[str], None] | None = None,
        input_text: str | None = None,
    ) -> CommandResult:
        if not self.cfg.host:
            return CommandResult(1, "", "SSH host is empty.", remote_cmd)

        if self.cfg.conda_env:
            if not re.fullmatch(r"[A-Za-z0-9_.-]+", self.cfg.conda_env):
                raise ValueError("Conda 环境名无效")
            remote_cmd = f"conda run --no-capture-output -n {self.cfg.conda_env} {remote_cmd}"
        return _invoke(self._base_ssh_args() + [remote_cmd], input_text, timeout_sec, on_line)

    def execute(self, command, timeout_sec, on_line, settings):
        script = _script(command, self.cfg.remote_workdir, timeout_sec, settings)
        return self.run(f"{self.cfg.python_bin} -X utf8 -u -", timeout_sec + 20, on_line, script)

    def upload_file(self, local_path: Path, remote_path: str, timeout_sec: int = 120) -> CommandResult:
        if not self.cfg.host:
            return CommandResult(1, "", "SSH host is empty.", f"upload {local_path}")
        import base64

        data_b64 = base64.b64encode(Path(local_path).read_bytes()).decode("ascii")
        py = self.cfg.python_bin or "python"
        script = (
            "import base64, pathlib, sys\n"
            f"p = pathlib.Path({remote_path!r}).expanduser()\n"
            "p.parent.mkdir(parents=True, exist_ok=True)\n"
            f"p.write_bytes(base64.b64decode({data_b64!r}))\n"
            "print('UPLOADED', p)\n"
        )
        res = self.run(f"{py} -", timeout_sec=timeout_sec, input_text=script)
        return res

    def test_connection(self) -> tuple[bool, str]:
        py = self.cfg.python_bin or "python"
        script = (
            "import platform, subprocess; "
            "print('OK', platform.node(), platform.system()); "
            "r = subprocess.run(['nvidia-smi','--query-gpu=name,memory.total,memory.free','--format=csv,noheader'], capture_output=True, text=True); "
            "print(r.stdout.strip() if r.returncode==0 else 'NO_GPU')"
        )
        res = self.run(f"{py} -", timeout_sec=25, input_text=script)
        if res.returncode == 0 and "OK" in res.stdout:
            return True, res.stdout.strip()
        return False, (res.stderr or res.stdout or "SSH connection failed").strip()

    def upload_asset(self, local_path: Path, remote_path: str) -> None:
        args = self._base_ssh_args()
        flags = ["-P" if item == "-p" else item for item in args[1:-1]]
        try:
            result = subprocess.run(
                ["scp", "-q", *flags, str(local_path.resolve()), f"{args[-1]}:{remote_path}"],
                capture_output=True, text=True, errors="replace", timeout=1800,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError("SSH 资源同步超时") from None
        if result.returncode:
            raise RuntimeError(f"SSH 资源同步失败 · {result.stderr[-600:]}")


def _guarded(command, directory, timeout, settings):
    """Runs on the execution host, including when the SSH client only sees stdout."""
    import json
    import os
    import pathlib
    import signal
    import subprocess
    import sys

    work = pathlib.Path(directory).expanduser()
    work.mkdir(parents=True, exist_ok=True)
    os.environ["PAPER_REPRO_SETTINGS"] = json.dumps(settings)
    os.environ.pop("DEEPSEEK_API_KEY", None)
    os.environ["PYTHONUTF8"] = "1"
    os.environ["PATH"] = str(pathlib.Path(sys.executable).parent) + os.pathsep + os.environ["PATH"]
    child = subprocess.Popen(
        command, shell=True, cwd=work, stdin=subprocess.DEVNULL,
        start_new_session=os.name != "nt", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        sys.exit(child.wait(timeout=timeout))
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(child.pid), "/T", "/F"], capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        else:
            os.killpg(child.pid, signal.SIGKILL)
        child.wait(timeout=5)
        print(f"Command timed out after {timeout}s")
        sys.exit(124)


def _script(command, directory, timeout, settings):
    return (
        inspect.getsource(_guarded) + "\n_guarded(*" + ascii((command, str(directory), timeout, settings)) + ")\n"
    )


def _invoke(args, script, timeout, on_line):
    import threading

    with subprocess.Popen(
        args,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf8",
        errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as proc:
        timer = threading.Timer(timeout, proc.kill)
        timer.start()
        lines = []
        try:
            if script:
                proc.stdin.write(script)
            proc.stdin.close()
            for line in proc.stdout:
                line = line.rstrip("\r\n")
                lines.append(line)
                if on_line:
                    on_line(line)
            proc.wait()
        except BaseException:
            proc.kill()
            raise
        finally:
            timer.cancel()
    return CommandResult(proc.returncode, "\n".join(lines), "", args[-1])


def run_local(command, cwd=None, timeout_sec=600, on_line=None, settings=None):
    return _invoke(
        [sys.executable, "-X", "utf8", "-u", "-"],
        _script(command, cwd or ".", timeout_sec, settings or {}),
        timeout_sec + 10,
        on_line,
    )
