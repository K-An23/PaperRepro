"""Hardware resource probing (local & remote SSH) and adaptation proposal generator."""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys

from .schemas import (
    AdaptationProposal,
    GPUInfo,
    PaperResourceRequirement,
    ResourceProfile,
    SSHConfig,
)
from .ssh_runner import SSHRunner


def _parse_nvidia_smi(output: str) -> list[GPUInfo]:
    gpus: list[GPUInfo] = []
    for idx, line in enumerate(output.strip().splitlines()):
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 3:
            continue
        try:
            name = parts[0]
            total_mb = int(float(parts[1]))
            free_mb = int(float(parts[2]))
            util = int(float(parts[3])) if len(parts) > 3 and parts[3].replace(".", "", 1).isdigit() else 0
            gpus.append(
                GPUInfo(
                    index=idx,
                    name=name,
                    memory_total_mb=total_mb,
                    memory_free_mb=free_mb,
                    utilization_pct=util,
                )
            )
        except ValueError:
            continue
    return gpus


def probe_local_resources() -> ResourceProfile:
    gpus: list[GPUInfo] = []
    raw_parts: list[str] = []
    try:
        smi = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.free,utilization.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if smi.returncode == 0:
            gpus = _parse_nvidia_smi(smi.stdout)
            raw_parts.append(smi.stdout.strip())
    except Exception:
        raw_parts.append("nvidia-smi unavailable locally")

    disk_free_gb = round(shutil.disk_usage(os.getcwd()).free / (1024**3), 2)
    ram_total_gb = 0.0
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            ram_total_gb = round(stat.ullTotalPhys / (1024**3), 2)
    except Exception:
        ram_total_gb = 0.0

    torch_ver = ""
    cuda_ver = ""
    try:
        import torch  # type: ignore

        torch_ver = torch.__version__
        cuda_ver = str(torch.version.cuda or "")
    except Exception:
        pass

    return ResourceProfile(
        target="local",
        hostname=platform.node(),
        os_info=f"{platform.system()} {platform.release()}",
        cpu_count=os.cpu_count() or 1,
        ram_total_gb=ram_total_gb,
        disk_free_gb=disk_free_gb,
        cuda_version=cuda_ver,
        python_version=sys.version.split()[0],
        torch_version=torch_ver,
        gpus=gpus,
        raw_output="\n".join(raw_parts),
    )


def probe_ssh_resources(ssh_cfg: SSHConfig) -> ResourceProfile:
    runner = SSHRunner(ssh_cfg)
    probe_script = (
        "import json, os, platform, shutil, subprocess, sys, pathlib\n"
        f"work = pathlib.Path({ssh_cfg.remote_workdir!r}).expanduser()\n"
        "work.mkdir(parents=True, exist_ok=True)\nos.chdir(work)\n"
        "info = {\n"
        "  'hostname': platform.node(),\n"
        "  'os': f'{platform.system()} {platform.release()}',\n"
        "  'cpus': os.cpu_count() or 1,\n"
        "  'python': sys.version.split()[0],\n"
        "  'disk_free_gb': round(shutil.disk_usage('.').free / 1073741824, 2),\n"
        "  'ram_gb': 0.0,\n"
        "  'torch': '',\n"
        "  'cuda': '',\n"
        "  'gpu_raw': '',\n"
        "}\n"
        "try:\n"
        "  import torch\n"
        "  info['torch'] = torch.__version__\n"
        "  info['cuda'] = str(torch.version.cuda or '')\n"
        "except Exception:\n"
        "  pass\n"
        "try:\n"
        "  r = subprocess.run(['nvidia-smi', '--query-gpu=name,memory.total,memory.free,utilization.gpu', '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=10)\n"
        "  if r.returncode == 0:\n"
        "    info['gpu_raw'] = r.stdout.strip()\n"
        "except Exception:\n"
        "  pass\n"
        "print('__JSON__' + json.dumps(info))\n"
    )
    py = ssh_cfg.python_bin or "python"
    res = runner.run(f"{py} -", timeout_sec=35, input_text=probe_script)
    if res.returncode != 0 or "__JSON__" not in res.stdout:
        raise RuntimeError(f"SSH resource probe failed: {res.stderr or res.stdout}")

    info: dict = {}
    for line in res.stdout.splitlines():
        if line.startswith("__JSON__"):
            try:
                info = json.loads(line[len("__JSON__"):])
            except json.JSONDecodeError:
                pass

    return ResourceProfile(
        target="ssh",
        hostname=info.get("hostname", ssh_cfg.host),
        os_info=info.get("os", "Unknown"),
        cpu_count=int(info.get("cpus", 1)),
        ram_total_gb=float(info.get("ram_gb", 0.0)),
        disk_free_gb=float(info.get("disk_free_gb", 0.0)),
        cuda_version=str(info.get("cuda", "")),
        python_version=str(info.get("python", "")),
        torch_version=str(info.get("torch", "")),
        gpus=_parse_nvidia_smi(info.get("gpu_raw", "")),
        raw_output=res.stdout.strip(),
    )


def evaluate_resource_fit(
    profile: ResourceProfile,
    req: PaperResourceRequirement,
) -> AdaptationProposal:
    """Compare available hardware against paper requirement; propose adaptation if insufficient."""
    avail_vram = sum(sorted((g.memory_free_mb for g in profile.gpus), reverse=True)[:max(1,req.min_gpus)]) / 1024
    avail_gpus = len(profile.gpus)

    if avail_vram >= req.estimated_vram_gb and avail_gpus >= req.min_gpus:
        return AdaptationProposal(
            needed=False,
            reason=f"当前可用显存 {avail_vram:.1f} GB ({avail_gpus} 卡) 满足论文所需 {req.estimated_vram_gb:.1f} GB ({req.min_gpus} 卡)，可按原论文完整设置复现。",
            original_setting={
                "vram_gb": req.estimated_vram_gb,
                "gpus": req.min_gpus,
                "base_model": req.base_model or "paper-default",
                "dataset": req.dataset_name or "paper-default",
                "precision": "bf16",
                "mode": "full_original",
            },
            adapted_setting={
                "vram_gb": req.estimated_vram_gb,
                "gpus": req.min_gpus,
                "base_model": req.base_model or "paper-default",
                "dataset": req.dataset_name or "paper-default",
                "precision": "bf16",
                "mode": "full_original",
            },
            conclusion_impact_analysis="完全忠实原论文配置，无降配影响。",
            estimated_vram_gb=min(avail_vram, req.estimated_vram_gb),
            estimated_minutes=round(req.estimated_hours_full * 60.0, 1),
            approved=True,
        )

    # Resource insufficient: craft a principled adaptation plan that preserves core conclusions
    if avail_vram >= 20.0:
        # Typical 24GB GPU (e.g. RTX 3090/4090/A10G)
        adapted = {
            "precision": "bf16 + gradient_checkpointing",
            "micro_batch_size": 2,
            "gradient_accumulation_steps": 16,
            "effective_batch_size": "保持与原论文一致",
            "peft_or_quant": "QLoRA (4-bit NF4) 或 LoRA r=16（若原模型 >7B）; <=3B 可全参+GC",
            "seeds": [42, 123, 456],
            "eval_protocol": "完整保留原论文主实验与消融评测协议，请核对实际脚本是否遵循此设置",
        }
        est_vram = min(round(avail_vram * 0.85, 1), 21.5)
        est_min = round(max(15.0, req.estimated_hours_full * 60.0 * 0.65), 1)
        impact = (
            "保持有效 Batch Size、学习率调度、核心方法模块与评测集完全不变，"
            "仅通过梯度检查点、梯度累积与 4-bit/LoRA 降低峰值显存；"
            "若原论文为超大模型(>13B)，建议同族小尺寸基座(如 1.5B–7B)验证方法相对增量与消融方向性。"
            "适配后须重新验证方法趋势和消融归因，绝对分数可能与大模型原表存在偏移。"
        )
    elif avail_vram >= 8.0:
        adapted = {
            "precision": "fp16/bf16 + 4-bit QLoRA + gradient_checkpointing",
            "micro_batch_size": 1,
            "gradient_accumulation_steps": 32,
            "base_model_scale": "缩放到 0.5B–3B 同族基座",
            "dataset_subset": "分层采样 30%–50% 训练集，保持验证/测试集完整或固定子集",
            "seeds": [42, 123, 456],
        }
        est_vram = round(avail_vram * 0.85, 1)
        est_min = round(max(20.0, req.estimated_hours_full * 45.0), 1)
        impact = (
            "在中等显存下采用同族小模型 + 分层子集，可检验核心机制与消融趋势是否成立，"
            "但绝对指标不可直接与论文大模型全量结果画等号，将以相对增益与统计显著性为核心判据。"
        )
    else:
        adapted = {
            "device": "CPU / 微型代理模型验证",
            "base_model_scale": "微型模型 (<=150M) 或合成/小规模公开基准",
            "seeds": [42, 123, 456],
            "note": "强烈建议接入远程 24GB+ GPU 主机执行正式复现",
        }
        est_vram = 0.0
        est_min = 15.0
        impact = (
            "当前环境无可用独立 GPU（或显存 <8GB），仅能验证代码逻辑正确性与小规模算法趋势，"
            "无法严格复现论文大模型指标。建议配置 SSH 24GB GPU 主机后复现。"
        )

    reason = (
        f"论文完整复现预计需 {req.estimated_vram_gb:.1f} GB 显存 ({req.min_gpus} 卡)，"
        f"当前目标机器仅检测到 {avail_vram:.1f} GB ({avail_gpus} 卡)，不足以原样运行。"
    )
    return AdaptationProposal(
        needed=True,
        reason=reason,
        original_setting={
            "vram_gb": req.estimated_vram_gb,
            "gpus": req.min_gpus,
            "base_model": req.base_model or "paper-default",
            "dataset": req.dataset_name or "paper-default",
            "estimated_hours": req.estimated_hours_full,
        },
        adapted_setting=adapted,
        conclusion_impact_analysis=impact,
        estimated_vram_gb=est_vram,
        estimated_minutes=est_min,
        approved=None,
    )
