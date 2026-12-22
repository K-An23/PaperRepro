"""Only the desktop process reads the DeepSeek credential."""

import json
import os
from pathlib import Path
import subprocess

MODEL = os.getenv("ZIAN_DEEPSEEK_MODEL", "deepseek-flash")


def credential():
    if os.getenv("DEEPSEEK_API_KEY", "").strip():
        return os.environ["DEEPSEEK_API_KEY"].strip()
    if os.name == "nt" and (Path(os.environ["LOCALAPPDATA"]) / "ZIAN_AI/deepseek.dpapi").is_file():
        script = (
            "$s=Get-Content -LiteralPath (Join-Path $env:LOCALAPPDATA 'ZIAN_AI/deepseek.dpapi') "
            "| ConvertTo-SecureString; [Console]::Write([Net.NetworkCredential]::new('', $s).Password)"
        )
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            env={k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"},
            capture_output=True,
            timeout=15,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if not proc.returncode and proc.stdout.strip():
            return proc.stdout.decode().strip()
    raise RuntimeError("请在工作台所在机器配置 DEEPSEEK_API_KEY 或 Windows 用户凭据")


def request_json(system, evidence, limit=1200):
    import httpx

    key = credential()
    payload = {
        "model": MODEL,
        "temperature": 0,
        "max_tokens": limit,
        "thinking": {"type": "disabled"},
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system + " Return a JSON object only."},
            {"role": "user", "content": json.dumps(evidence, ensure_ascii=False, allow_nan=False)},
        ],
    }
    try:
        with httpx.Client(timeout=150.0, follow_redirects=False) as client:
            response = client.post(
                "https://api.deepseek.com/chat/completions",
                headers={"Authorization": "Bearer " + key},
                json=payload,
            )
            if response.status_code != 200:
                raise RuntimeError(f"DeepSeek HTTP {response.status_code}，请检查网络、额度和凭据")
            data = response.json()
            item = data["choices"][0]
            if item["finish_reason"] != "stop":
                raise RuntimeError("DeepSeek 输出未完整结束")
            result = json.loads(item["message"]["content"])
            if not isinstance(result, dict):
                raise ValueError
            return result, {
                "model": data.get("model", MODEL),
                "tokens": data.get("usage", {}).get("total_tokens"),
            }
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
        raise RuntimeError("DeepSeek 请求失败或响应格式不正确，未切换模型") from None
