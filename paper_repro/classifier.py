"""Fine-grained, actionable multi-label taxonomy for agent-oriented KB indexing.

Design rule from user spec:
- NEVER use a generic "Other / 其他" bucket.
- Every paper must land in concrete, actionable categories aligned with RSI fine-tuning
  modules and research capabilities so agents can retrieve and apply methods directly.
- Supports assigning a single paper to multiple categories simultaneously.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CategorySpec:
    slug: str
    name_zh: str
    rsi_module: str  # data | model | optimizer | algorithm | metric | analyzer | systems
    description: str
    keywords: tuple[str, ...]


TAXONOMY: tuple[CategorySpec, ...] = (
    # --- Data module ---
    CategorySpec(
        slug="data/filtering-and-selection",
        name_zh="数据筛选与质量评估",
        rsi_module="data",
        description="样本质量打分、难度筛选、去重、噪声清洗与课程采样方法",
        keywords=(
            "data selection", "data filtering", "ifd", "perplexity", "dedup", "noisy label",
            "curriculum", "sample weighting", "coreset", "data pruning", "数据筛选", "去重", "噪声", "课程学习",
        ),
    ),
    CategorySpec(
        slug="data/synthesis-and-cot",
        name_zh="数据合成与思维链构造",
        rsi_module="data",
        description="合成指令数据、思维链(CoT)蒸馏、难例生成与偏好对构造",
        keywords=(
            "synthetic data", "chain-of-thought", "cot", "self-instruct", "evol-instruct",
            "preference pair", "rejection sampling", "distill", "思维链", "数据合成", "难例生成",
        ),
    ),
    # --- Model / PEFT module ---
    CategorySpec(
        slug="model/peft-and-adapters",
        name_zh="参数高效微调与适配器",
        rsi_module="model",
        description="LoRA、DoRA、QLoRA、AdaLoRA、Prefix/Adapter 等低秩与模块微调架构",
        keywords=(
            "lora", "dora", "qlora", "adapter", "peft", "low-rank", "rank allocation",
            "rslora", "pissa", "vera", "参数高效", "低秩", "适配器",
        ),
    ),
    CategorySpec(
        slug="model/quantization-and-compression",
        name_zh="量化与模型压缩",
        rsi_module="model",
        description="INT4/INT8/FP8 量化、剪枝、知识压缩与低显存部署",
        keywords=(
            "quantization", "awq", "gptq", "nf4", "fp8", "pruning", "sparsity", "compression",
            "量化", "剪枝", "稀疏", "压缩",
        ),
    ),
    CategorySpec(
        slug="model/architecture-and-attention",
        name_zh="模型架构与注意力机制",
        rsi_module="model",
        description="长上下文、高效注意力、MoE、位置编码与结构改进",
        keywords=(
            "attention", "flashattention", "moe", "mixture of experts", "rope", "long context",
            "kv cache", "ssm", "mamba", "注意力", "长上下文", "架构",
        ),
    ),
    # --- Optimizer module ---
    CategorySpec(
        slug="optimizer/adaptive-and-second-order",
        name_zh="优化器与学习率调度",
        rsi_module="optimizer",
        description="AdamW、Muon、Shampoo、GaLore、Sophia、8-bit 优化器与梯度裁剪/调度策略",
        keywords=(
            "optimizer", "adamw", "muon", "galore", "sophia", "shampoo", "adafactor",
            "lion", "schedule-free", "warmup", "learning rate", "优化器", "学习率", "正交更新",
        ),
    ),
    # --- Algorithm module ---
    CategorySpec(
        slug="algorithm/sft-and-instruction-tuning",
        name_zh="指令微调与监督训练",
        rsi_module="algorithm",
        description="SFT 损失设计、标签平滑、多任务平衡、防遗忘与正则化训练算法",
        keywords=(
            "sft", "supervised fine-tuning", "instruction tuning", "neftune", "catastrophic forgetting",
            "continual learning", "unlearning", "指令微调", "遗忘", "监督微调",
        ),
    ),
    CategorySpec(
        slug="algorithm/preference-and-rl",
        name_zh="偏好对齐与强化微调",
        rsi_module="algorithm",
        description="DPO、SimPO、ORPO、KTO、GRPO、PPO、RLHF 与奖励建模",
        keywords=(
            "dpo", "grpo", "ppo", "orpo", "simpo", "kto", "rlhf", "rlaif", "reinforcement",
            "preference optimization", "reward model", "对齐", "强化学习", "偏好优化",
        ),
    ),
    CategorySpec(
        slug="algorithm/distillation-and-opd",
        name_zh="知识蒸馏与在线蒸馏",
        rsi_module="algorithm",
        description="On-Policy Distillation (OPD)、Logit 蒸馏、特征蒸馏与自蒸馏",
        keywords=(
            "on-policy distillation", "opd", "knowledge distillation", "self-distillation",
            "logit distillation", "teacher-student", "蒸馏", "在线蒸馏",
        ),
    ),
    # --- Metric module ---
    CategorySpec(
        slug="metric/evaluation-and-benchmarks",
        name_zh="评测指标与基准方法",
        rsi_module="metric",
        description="LLM-as-a-Judge、多标签/分类评测、鲁棒性与统计检验评测框架",
        keywords=(
            "benchmark", "evaluation", "llm-as-a-judge", "calibration", "metric",
            "f1", "rouge", "pass@k", "评测", "基准", "指标",
        ),
    ),
    # --- Analyzer / Interpretability module ---
    CategorySpec(
        slug="analyzer/interpretability-and-attribution",
        name_zh="可解释性与数据归因分析",
        rsi_module="analyzer",
        description="数据影响函数、梯度归因、激活探针、特征电路与误差归因方法",
        keywords=(
            "interpretability", "influence function", "data attribution", "mechanistic",
            "probing", "saliency", "activation", "tracin", "less", "可解释", "归因", "贡献率",
        ),
    ),
    CategorySpec(
        slug="analyzer/safety-and-privacy",
        name_zh="安全、隐私与成员推理",
        rsi_module="analyzer",
        description="成员推理攻击(MIA)、机器遗忘(Unlearning)、越狱防御与对抗鲁棒性",
        keywords=(
            "membership inference", "mia", "unlearning", "jailbreak", "adversarial",
            "privacy", "safety", "hallucination", "成员推理", "安全", "隐私", "幻觉",
        ),
    ),
    # --- Training Systems / Efficiency ---
    CategorySpec(
        slug="systems/training-efficiency",
        name_zh="训练加速与显存优化",
        rsi_module="systems",
        description="Liger Kernel、FlashAttention、序列打包、梯度检查点与分布式通信优化",
        keywords=(
            "liger", "kernel fusion", "packing", "gradient checkpointing", "fsdp", "deepspeed",
            "zero", "throughput", "memory efficiency", "显存优化", "算子融合", "训练加速",
        ),
    ),
)

TAXONOMY_BY_SLUG: dict[str, CategorySpec] = {c.slug: c for c in TAXONOMY}


def classify_paper(
    title: str,
    overview: str = "",
    insight: str = "",
    metrics_text: str = "",
    max_categories: int = 4,
) -> tuple[list[str], list[str]]:
    """Classify a paper into concrete actionable categories (never 'other').

    Returns:
        (category_slugs, rsi_modules)
    """
    corpus = f"{title}\n{overview}\n{insight}\n{metrics_text}".lower()
    scored: list[tuple[int, CategorySpec]] = []

    for spec in TAXONOMY:
        hits = 0
        for kw in spec.keywords:
            if kw in corpus:
                # Title hits get higher weight
                hits += 3 if kw in title.lower() else 1
        if hits > 0:
            scored.append((hits, spec))

    scored.sort(key=lambda item: item[0], reverse=True)
    selected = [spec for _, spec in scored[:max_categories]]

    if not selected:
        # Fallback MUST still be concrete and actionable, never "other".
        # Infer from broad research intent words.
        if any(w in corpus for w in ("dataset", "sample", "corpus", "label", "数据")):
            selected = [TAXONOMY_BY_SLUG["data/filtering-and-selection"]]
        elif any(w in corpus for w in ("eval", "score", "judge", "test", "评测")):
            selected = [TAXONOMY_BY_SLUG["metric/evaluation-and-benchmarks"]]
        elif any(w in corpus for w in ("interpret", "explain", "analy", "probe", "分析")):
            selected = [TAXONOMY_BY_SLUG["analyzer/interpretability-and-attribution"]]
        elif any(w in corpus for w in ("layer", "weight", "parameter", "model", "模型")):
            selected = [TAXONOMY_BY_SLUG["model/peft-and-adapters"]]
        else:
            selected = [TAXONOMY_BY_SLUG["algorithm/sft-and-instruction-tuning"]]

    categories = [c.slug for c in selected]
    rsi_modules = sorted({c.rsi_module for c in selected})
    return categories, rsi_modules


def list_taxonomy() -> list[dict]:
    return [
        {
            "slug": c.slug,
            "name_zh": c.name_zh,
            "rsi_module": c.rsi_module,
            "description": c.description,
        }
        for c in TAXONOMY
    ]
