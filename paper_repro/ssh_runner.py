"""SSH remote execution and file sync helper using native OpenSSH (no extra deps required)."""

from __future__ import annotations

import os
import shlex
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
        args = [
            "ssh",
            "-o", "StrictHostKeyChecking=accept-new",
            "-o", f"ConnectTimeout={timeout_sec}",
            "-o", "BatchMode=yes",
            "-p", str(self.cfg.port),
        ]
        if self.cfg.key_path:
            args.extend(["-i", self.cfg.key_path])
        args.append(f"{self.cfg.user}@{self.cfg.host}")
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

        wrapped = remote_cmd
        if self.cfg.conda_env:
            wrapped = (
                f"source ~/miniconda3/etc/profile.d/conda.sh 2>/dev/null || "
                f"source ~/anaconda3/etc/profile.d/conda.sh 2>/dev/null || true; "
                f"conda activate {shlex.quote(self.cfg.conda_env)} 2>/dev/null || true; "
                f"{remote_cmd}"
            )

        cmd = self._base_ssh_args() + [wrapped]
        if on_line is None:
            proc = subprocess.run(
                cmd,
                input=input_text,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_sec,
            )
            return CommandResult(proc.returncode, proc.stdout, proc.stderr, remote_cmd)

        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        lines: list[str] = []
        assert proc.stdout is not None
        for line in proc.stdout:
            clean = line.rstrip("\r\n")
            lines.append(clean)
            on_line(clean)
        proc.wait(timeout=timeout_sec)
        return CommandResult(proc.returncode, "\n".join(lines), "", remote_cmd)

    def upload_file(self, local_path: Path, remote_path: str, timeout_sec: int = 120) -> CommandResult:
        if not self.cfg.host:
            return CommandResult(1, "", "SSH host is empty.", f"upload {local_path}")
        import base64

        data_b64 = base64.b64encode(Path(local_path).read_bytes()).decode("ascii")
        py = self.cfg.python_bin or "python"
        script = (
            "import base64, pathlib, sys\n"
            f"p = pathlib.Path({remote_path!r})\n"
            "p.parent.mkdir(parents=True, exist_ok=True)\n"
            f"p.write_bytes(base64.b64decode({data_b64!r}))\n"
            "print('UPLOADED', p)\n"
        )
        res = self.run(f"{py} -", timeout_sec=timeout_sec, input_text=script)
        if res.returncode != 0 and py == "python3":
            res = self.run("python -", timeout_sec=timeout_sec, input_text=script)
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
        if res.returncode != 0 and py == "python3":
            res = self.run("python -", timeout_sec=25, input_text=script)
        if res.returncode == 0 and "OK" in res.stdout:
            return True, res.stdout.strip()
        return False, (res.stderr or res.stdout or "SSH connection failed").strip()


def run_local(
    command: str,
    cwd: Path | None = None,
    timeout_sec: int = 600,
    on_line: Callable[[str], None] | None = None,
) -> CommandResult:
    """Execute a local shell command with optional streaming output."""
    if on_line is None:
        proc = subprocess.run(
            command,
            shell=True,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
        )
        return CommandResult(proc.returncode, proc.stdout, proc.stderr, command)

    proc = subprocess.Popen(
        command,
        shell=True,
        cwd=str(cwd) if cwd else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    lines: list[str] = []
    assert proc.stdout is not None
    for line in proc.stdout:
        clean = line.rstrip("\r\n")
        lines.append(clean)
        on_line(clean)
    proc.wait(timeout=timeout_sec)
    return CommandResult(proc.returncode, "\n".join(lines), "", command)
