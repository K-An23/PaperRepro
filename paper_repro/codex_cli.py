"""Call the locally authenticated Codex CLI for a structured experiment draft."""

import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory


def request_json(system, evidence, *, workspace):
    executable = shutil.which("codex")
    if executable is None:
        raise RuntimeError("找不到 Codex CLI，请检查工作台进程的 PATH")
    prompt = (
        system + "\nReturn exactly one JSON object, without markdown. "
        "Use the supplied evidence only and do not run tools.\n"
        + json.dumps(evidence, ensure_ascii=False, allow_nan=False)
    )
    with TemporaryDirectory(prefix=".codex-draft-", dir=workspace) as directory:
        result_path = Path(directory).resolve() / "result.json"
        try:
            process = subprocess.run(
                [executable, "-a", "never", "exec", "--ephemeral", "-s", "read-only",
                 "--ignore-user-config", "--ignore-rules", "--disable", "shell_tool", "--disable", "apps",
                 "-c", 'web_search="disabled"', "--skip-git-repo-check", "--color", "never", "-o", str(result_path), "-"],
                input=prompt, cwd=directory, capture_output=True, encoding="utf-8",
                errors="replace", timeout=600,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError("Codex CLI 生成超时（10 分钟）") from None
        except OSError as exc:
            raise RuntimeError(f"无法启动 Codex CLI（{exc.strerror}）") from None
        if process.returncode:
            raise RuntimeError(f"Codex CLI 退出码 {process.returncode}，请检查本机登录和网络")
        try:
            result = json.loads(result_path.read_text(encoding="utf-8"))
            if not isinstance(result, dict):
                raise ValueError
        except (OSError, ValueError):
            raise RuntimeError("Codex CLI 未返回有效的 JSON 对象") from None
    return result, {"model": "Codex CLI", "provider": "codex"}
