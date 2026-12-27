"""Fixed runner shipped to each host. External data is always JSON, never Python source on the host."""

import ast
import base64
import hashlib
import json
import math
import operator
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
    ast.FloorDiv: operator.floordiv,
    ast.Gt: operator.gt,
    ast.Lt: operator.lt,
    ast.GtE: operator.ge,
    ast.LtE: operator.le,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}
FUNCS = {
    "abs": abs,
    "min": min,
    "max": max,
    "sqrt": math.sqrt,
    "exp": math.exp,
    "sin": math.sin,
    "cos": math.cos,
}


def expression(source):
    if not isinstance(source, str) or len(source) > 450:
        raise ValueError("表达式过长")
    tree = ast.parse(source, mode="eval").body
    if len(list(ast.walk(tree))) > 150:
        raise ValueError("表达式过于复杂")

    def visit(n, env):
        if isinstance(n, ast.Name) and n.id in env:
            return env[n.id]
        if isinstance(n, ast.Constant) and type(n.value) in (float, int):
            return float(n.value)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -visit(n.operand, env)
        if isinstance(n, ast.IfExp):
            return visit(n.body if visit(n.test, env) else n.orelse, env)
        if isinstance(n, ast.Compare) and len(n.ops) == 1 and type(n.ops[0]) in OPS:
            return float(OPS[type(n.ops[0])](visit(n.left, env), visit(n.comparators[0], env)))
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            return OPS[type(n.op)](visit(n.left, env), visit(n.right, env))
        if (
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Name)
            and n.func.id in FUNCS
            and not n.keywords
        ):
            return FUNCS[n.func.id](*(visit(a, env) for a in n.args))
        raise ValueError("数值规则不支持该表达式")

    return lambda env: visit(tree, env)


def calculate(spec):
    n = spec["samples"]
    if type(n) != int or not 1 <= n <= 10000 or len(spec["seeds"]) not in range(1, 11):
        raise ValueError("样本数或种子数超出数值执行器限制")
    functions = {name: expression(spec[name]) for name in ("label", "prediction")}
    out = []
    for seed in spec["seeds"]:
        rows = []
        for i in range(n):
            env = {"i": float(i), "seed": float(seed), "k": float(spec["k"])}
            pair = [float(fn(env)) for fn in functions.values()]
            if not all(math.isfinite(v) and abs(v) <= 1e12 for v in pair):
                raise ValueError("数值异常")
            rows.append(pair)
        out.append(rows)
    return out


def gpu_info():
    try:
        s = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=index,uuid,name,memory.total,memory.free,utilization.gpu",
                "--format=csv,noheader,nounits",
            ],
            timeout=8,
            text=True,
            stderr=subprocess.DEVNULL,
        )
        return [
            {
                "index": int(i),
                "uuid": u,
                "name": name,
                "total": int(total),
                "free": int(free),
                "usage": int(usage),
            }
            for i, u, name, total, free, usage in (row.split(", ") for row in s.strip().splitlines())
        ]
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


@contextmanager
def exclusive(path, *, wait=False):
    file = path.open("a+b")
    try:
        if os.name == "nt":
            import msvcrt

            file.seek(0)
            while True:
                try:
                    msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except PermissionError:
                    if not wait:
                        raise
                    time.sleep(0.3)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        file.close()


def docker(*args, timeout=15):
    return subprocess.run(
        ["docker", *args], capture_output=True, text=True, errors="replace", timeout=timeout, check=False
    )


def container(job, folder):
    name = "paperrepro-" + folder.name
    image = job["image"]
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9./_:-]+@sha256:[a-f0-9]{64}", image):
        raise ValueError("未配置固定摘要的实验镜像")
    probe = docker("inspect", "--type", "container", "-f", "{{json .State}}", name)
    if probe.returncode:
        if "no such" not in probe.stderr.lower():
            raise RuntimeError("无法确认容器状态，已暂停派发")
        if docker("image", "inspect", image).returncode:
            raise ValueError("目标机器缺少固定版本的实验镜像")
        gpu = job.get("gpu")
        params = [
            "--network=none",
            "--read-only",
            "--user=65534:65534",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--pids-limit=256",
            "--cpus=4",
            "--memory=16g",
            "--tmpfs=/tmp:rw,nosuid,nodev,size=1g",
            "--log-opt=max-size=5m",
            "--log-opt=max-file=1",
        ]
        if gpu:
            info = next((g for g in gpu_info() if g["uuid"] == gpu), None)
            if not info or info["free"] < job["needed"] or info["usage"] > 10:
                return {"wait": "设备忙，等待充足显存"}
            params += ["--gpus", "device=" + gpu]
        code = base64.b64decode(job["code"], validate=True)
        if hashlib.sha256(code).hexdigest() != job["script_hash"]:
            raise ValueError("脚本校验失败")
        script = folder / "experiment.py"
        script.write_bytes(code)
        params += ["--mount", f"type=bind,src={script.resolve()},dst=/experiment.py,readonly"]
        assets = {}
        for label, src in job["assets"].items():
            if not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", label) or "," in src:
                raise ValueError("无效的资源挂载")
            assets[label] = "/assets/" + label
            params += ["--mount", f"type=bind,src={src},dst=/assets/{label},readonly"]
        params += [
            "-e",
            "PAPER_REPRO_SETTINGS=" + json.dumps({"assets": assets}),
            "-e",
            "HF_HUB_OFFLINE=1",
            "-e",
            "HOME=/tmp",
            "--workdir=/tmp",
            "--entrypoint=timeout",
        ]
        made = docker(
            "create",
            "--name",
            name,
            "--pull=never",
            *params,
            image,
            "-k",
            "10",
            str(job["timeout"]),
            "python",
            "-I",
            "-u",
            "/experiment.py",
            "--variant",
            job["variant"],
            "--seeds",
            *map(str, job["seeds"]),
            timeout=60,
        )
        if made.returncode:
            raise RuntimeError("容器创建失败，请检查 GPU、挂载及镜像配置")
        status = "created"
    else:
        status = json.loads(probe.stdout)["Status"]
    if status == "created":
        if docker("start", name, timeout=60).returncode:
            raise RuntimeError("容器启动待核实")
        return {"wait": "已启动隔离实验"}
    if status != "exited":
        return {"wait": "隔离实验运行中"}
    state = json.loads(probe.stdout)
    logs = docker("logs", "--tail", "200", name)
    if state["ExitCode"] != 0 or logs.returncode:
        return {"failed": "隔离实验退出，状态码 " + str(state["ExitCode"])}
    rows = [
        json.loads(l.split(":", 1)[1])
        for l in logs.stdout.splitlines()
        if l.startswith("PAPER_REPRO_METRIC:")
    ]
    if len(rows) != 1:
        return {"failed": "未获得唯一的指标回执"}
    return {"metrics": rows[0]}


def run(job, root):
    key = hashlib.sha256(json.dumps(job, sort_keys=True, allow_nan=False).encode()).hexdigest()
    folder = root / key
    folder.mkdir(parents=True, exist_ok=True)
    receipt = folder / "receipt.json"
    with exclusive(folder / "job.lock"):
        if receipt.exists():
            return json.loads(receipt.read_text(encoding="utf8"))
        if job["mode"] == "numeric":
            result = {"predictions": calculate(job)}
        else:
            gpu = job.get("gpu") or "cpu"
            if not re.fullmatch("[A-Za-z0-9-]+", gpu):
                raise ValueError("无效设备")
            with exclusive(root / (gpu + ".lock")):
                claim = root / (gpu + ".owner")
                if claim.exists() and claim.read_text() != key:
                    return {"wait": "已有实验占用该设备"}
                if not claim.exists():
                    claim.write_text(key)
                try:
                    result = container(job, folder)
                except ValueError:
                    claim.unlink(missing_ok=True)
                    raise
                if result.get("wait", "").startswith("设备忙") or "wait" not in result:
                    claim.unlink(missing_ok=True)
                if "wait" in result:
                    return result
        result["id"] = key
        tmp = receipt.with_suffix(".tmp")
        with tmp.open("w", encoding="utf8") as f:
            json.dump(result, f, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(receipt)
        return result


def main(payload):
    try:
        if payload["mode"] == "probe":
            import shutil

            ready = False
            if shutil.which("docker"):
                try:
                    ready = docker("info", "--format", "{{.ServerVersion}}", timeout=6).returncode == 0
                except subprocess.SubprocessError:
                    pass
            result = {"gpus": gpu_info(), "docker": ready, "at": time.time()}
        else:
            result = run(payload, Path(payload["root"]).expanduser())
    except (ValueError, ArithmeticError, SyntaxError, TypeError) as e:
        result = {"rejected": str(e)[:180]}
    except (RuntimeError, OSError, subprocess.SubprocessError) as e:
        result = {"unknown": str(e)[:180]}
    print("STUDIO " + json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main(
        json.loads(Path(sys.argv[1]).read_text(encoding="utf8"))
        if len(sys.argv) > 1
        else json.load(sys.stdin)
    )
