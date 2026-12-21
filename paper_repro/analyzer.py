"""Statistical comparison, ablation attribution audit, and strict value judgment."""

from __future__ import annotations

import math
import statistics
from pathlib import Path

from .schemas import (
    AblationAudit,
    ComparisonVerdict,
    MetricRecord,
    ValueAssessment,
    ValueDecision,
)


def extract_pdf_excerpt(pdf_path: str, max_chars: int = 12000) -> str:
    """Best-effort extract text from a local PDF file."""
    path = Path(pdf_path)
    if not path.is_file():
        return ""
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(path))
        chunks: list[str] = []
        total = 0
        for page in reader.pages:
            txt = page.extract_text() or ""
            chunks.append(txt)
            total += len(txt)
            if total >= max_chars:
                break
        return "\n".join(chunks)[:max_chars]
    except Exception:
        return ""


def _t_critical_95(df: int) -> float:
    """Two-tailed 95% t critical values for small sample sizes (multi-seed)."""
    table = {
        1: 12.706,
        2: 4.303,
        3: 3.182,
        4: 2.776,
        5: 2.571,
        6: 2.447,
        7: 2.365,
        8: 2.306,
        9: 2.262,
        10: 2.228,
    }
    if df <= 0:
        return 1.96
    return table.get(df, 1.96)


def _approx_two_tailed_p(t_stat: float, df: int) -> float:
    """Conservative normal/t tail p-value approximation without scipy dependency."""
    z = abs(t_stat)
    if df <= 2:
        # Penalize tiny df conservatively
        z = z * 0.72
    elif df <= 5:
        z = z * 0.88
    return max(1e-6, min(1.0, math.erfc(z / math.sqrt(2.0))))


def compute_metric_stats(record: MetricRecord, match_tolerance_pct: float = 1.0) -> MetricRecord:
    """Fill mean, std, 95% CI, delta, delta_pct, p_value and status for a MetricRecord."""
    vals = list(record.repro_values)
    if not vals:
        record.status = ComparisonVerdict.INCONCLUSIVE
        return record

    mean = statistics.fmean(vals)
    std = statistics.stdev(vals) if len(vals) >= 2 else 0.0
    record.repro_mean = round(mean, 4)
    record.repro_std = round(std, 4)

    if len(vals) >= 2:
        se = std / math.sqrt(len(vals))
        half = _t_critical_95(len(vals) - 1) * se
        record.ci_low = round(mean - half, 4)
        record.ci_high = round(mean + half, 4)
    else:
        record.ci_low = round(mean, 4)
        record.ci_high = round(mean, 4)

    if record.paper_value is not None:
        raw_delta = mean - record.paper_value
        aligned_delta = raw_delta if record.higher_is_better else -raw_delta
        denom = abs(record.paper_value) if abs(record.paper_value) > 1e-9 else 1.0
        delta_pct = (aligned_delta / denom) * 100.0
        record.delta = round(raw_delta, 4)
        record.delta_pct = round(delta_pct, 2)

        if len(vals) >= 2 and std > 1e-9:
            t_stat = (mean - record.paper_value) / (std / math.sqrt(len(vals)))
            record.p_value = round(_approx_two_tailed_p(t_stat, len(vals) - 1), 4)
        elif len(vals) >= 2 and abs(raw_delta) > 1e-9:
            record.p_value = 0.001

        if delta_pct > match_tolerance_pct:
            record.status = ComparisonVerdict.SURPASSED
        elif delta_pct < -match_tolerance_pct:
            record.status = ComparisonVerdict.BELOW
        else:
            record.status = ComparisonVerdict.MATCHED
    return record


def audit_ablations(metrics: list[MetricRecord]) -> AblationAudit:
    """Detect main-vs-ablation discrepancies and propose diagnostic ablations.

    Core rule from user spec:
    - If main experiment looks good, yet ablations do NOT show meaningful drops when
      removing claimed components, the main gain likely comes from hidden confounders
      (data cleaning, lr/batch tuning, prompt template, seed luck, etc.).
      -> Flag suspicious_discrepancy and propose concrete diagnostic ablations!
    - If main experiment itself is poor, question the paper's core insight directly.
    """
    main_metrics = [m for m in metrics if m.experiment_type == "main" and m.repro_mean is not None]
    ablation_metrics = [m for m in metrics if m.experiment_type == "ablation" and m.repro_mean is not None]
    diag_metrics = [m for m in metrics if m.experiment_type == "diagnostic" and m.repro_mean is not None]

    if not main_metrics:
        return AblationAudit(
            main_strong=False,
            ablation_consistent=False,
            suspicious_discrepancy=False,
            diagnosis="尚未获得主实验指标，无法进行消融一致性审计。",
        )

    primary = main_metrics[0]
    main_strong = primary.status in (ComparisonVerdict.SURPASSED, ComparisonVerdict.MATCHED) or (
        primary.delta_pct is not None and primary.delta_pct >= -3.0
    )

    # Check whether removing components in ablations actually hurts performance
    # compared to the main method (on the same metric_name)
    same_metric_ablations = [a for a in ablation_metrics if a.metric_name == primary.metric_name]
    weak_ablation_hits: list[str] = []
    strong_ablation_hits: list[str] = []

    for ab in same_metric_ablations:
        assert primary.repro_mean is not None and ab.repro_mean is not None
        # Positive drop means removing component degraded performance (supports paper's claim)
        drop = (primary.repro_mean - ab.repro_mean) if primary.higher_is_better else (ab.repro_mean - primary.repro_mean)
        denom = abs(primary.repro_mean) if abs(primary.repro_mean) > 1e-9 else 1.0
        drop_pct = (drop / denom) * 100.0
        if drop_pct < 0.8:
            weak_ablation_hits.append(f"{ab.variant_name} (相对主方法变化 {-drop_pct:+.2f}%)")
        else:
            strong_ablation_hits.append(f"{ab.variant_name} (移除后下降 {drop_pct:.2f}%)")

    suspicious = bool(main_strong and same_metric_ablations and len(weak_ablation_hits) >= max(1, len(same_metric_ablations) // 2 + (len(same_metric_ablations) % 2)))

    if suspicious:
        proposed = [
            "诊断消融 A：关闭核心创新模块但保留完全相同的超参/优化器/数据预处理（验证是否为工程超参红利）",
            "诊断消融 B：将核心模块替换为等价参数量/计算量的随机或恒等模块（验证是否为容量或训练步数红利）",
            "诊断消融 C：更换 3 个新随机种子并检查数据划分/早停泄漏（验证是否为偶然方差或验证集过拟合）",
        ]
        executed = [d.variant_name for d in diag_metrics]
        finding = (
            f"已执行 {len(executed)} 项补充诊断消融：" + "；".join(executed)
            if executed
            else "待执行补充诊断消融以定位主实验性能的真实驱动因素。"
        )
        return AblationAudit(
            main_strong=True,
            ablation_consistent=False,
            suspicious_discrepancy=True,
            diagnosis=(
                f"警告：主实验指标表现良好（{primary.metric_name}={primary.repro_mean}），"
                f"但消融实验不尽如人意——移除声称的核心构件后性能几乎未下降甚至持平/反超："
                f"{'; '.join(weak_ablation_hits)}。这强烈暗示主实验优势并非来自论文声称的核心构件，"
                f"而可能源于隐藏的实现细节、超参调优、数据清洗或基线欠调。"
            ),
            extra_ablations_proposed=proposed,
            extra_ablations_executed=executed,
            root_cause_finding=finding,
        )

    if not main_strong:
        return AblationAudit(
            main_strong=False,
            ablation_consistent=bool(strong_ablation_hits),
            suspicious_discrepancy=False,
            diagnosis=(
                f"主实验效果不佳（{primary.metric_name}={primary.repro_mean} vs 论文 {primary.paper_value}，"
                f"差距 {primary.delta_pct:+.2f}%）。需严格审视论文核心 Idea/Insight 的有效性与可复现性，不可盲信原文结论。"
                if primary.delta_pct is not None
                else "主实验结果偏弱，需审视核心假设。"
            ),
            extra_ablations_executed=[d.variant_name for d in diag_metrics],
        )

    return AblationAudit(
        main_strong=True,
        ablation_consistent=True,
        suspicious_discrepancy=False,
        diagnosis=(
            f"主实验与消融实验方向一致：{'; '.join(strong_ablation_hits)}，移除核心构件导致显著退化，支持论文归因。"
            if strong_ablation_hits
            else "主实验已复现；未提供同口径消融项或待补充消融对比。"
        ),
        extra_ablations_executed=[d.variant_name for d in diag_metrics],
    )


def evaluate_paper_value(
    title: str,
    metrics: list[MetricRecord],
    ablation_audit: AblationAudit,
) -> ValueAssessment:
    """Produce a one-line reproduction verdict + strict, unvarnished value judgment."""
    computed = [compute_metric_stats(m) for m in metrics]
    main_metrics = [m for m in computed if m.experiment_type == "main" and m.repro_mean is not None]
    ablation_metrics = [m for m in computed if m.experiment_type == "ablation" and m.repro_mean is not None]

    if not main_metrics:
        return ValueAssessment(
            comparison_verdict=ComparisonVerdict.INCONCLUSIVE,
            one_line_summary="复现尚未产生有效主实验结果，暂无法判定。",
            value_decision=ValueDecision.NOT_VALUABLE,
            statistical_support="缺少多随机种子主实验数据。",
            solves_claimed_problem=False,
            critical_review="当前无有效实验数据支撑论文主张。",
            recommended_for_kb=False,
        )

    primary = main_metrics[0]
    verdict = primary.status
    zh_verdict = {
        ComparisonVerdict.SURPASSED: "超越论文结果",
        ComparisonVerdict.MATCHED: "持平论文结果",
        ComparisonVerdict.BELOW: "不如论文结果",
        ComparisonVerdict.INCONCLUSIVE: "暂无法判定",
    }[verdict]

    gap_str = f"（{primary.metric_name}: 复现 {primary.repro_mean} vs 论文 {primary.paper_value}，差距 {primary.delta_pct:+.2f}%）" if primary.paper_value is not None and primary.delta_pct is not None else f"（{primary.metric_name}: 复现 {primary.repro_mean}）"
    one_line = f"{zh_verdict}{gap_str}"

    # Check statistical support across main vs ablations (even if absolute score < paper's polished claim)
    stat_sig_ablation = False
    ablation_gains: list[str] = []
    for ab in ablation_metrics:
        if ab.metric_name == primary.metric_name and ab.repro_mean is not None and primary.repro_mean is not None:
            gain = (primary.repro_mean - ab.repro_mean) if primary.higher_is_better else (ab.repro_mean - primary.repro_mean)
            denom = abs(ab.repro_mean) if abs(ab.repro_mean) > 1e-9 else 1.0
            gain_pct = (gain / denom) * 100.0
            # Two-sample approximate significance when both have multi-seed std
            se = math.sqrt(((primary.repro_std or 0.0) ** 2) / max(1, len(primary.repro_values)) + ((ab.repro_std or 0.0) ** 2) / max(1, len(ab.repro_values)))
            if gain > 0 and (se < 1e-9 or gain / se >= 2.1):
                stat_sig_ablation = True
                ablation_gains.append(f"相对 {ab.variant_name} 显著提升 {gain_pct:+.2f}%")

    # Strict, unvarnished judgment following user's philosophy
    caveats: list[str] = []
    if ablation_audit.suspicious_discrepancy:
        value_decision = ValueDecision.NOT_VALUABLE
        solves = False
        recommended = False
        critical = (
            f"严格否决入库：尽管《{title}》主实验表现尚可，但消融实验未能证明其声称的核心组件真正带来增益。"
            f"{ablation_audit.diagnosis} 在排除工程超参或隐藏因素之前，该论文的核心 Insight 经不起推敲。"
        )
        caveats.append("主实验与消融实验存在显著归因矛盾")
    elif verdict in (ComparisonVerdict.SURPASSED, ComparisonVerdict.MATCHED):
        if ablation_audit.ablation_consistent:
            value_decision = ValueDecision.VALUABLE
            solves = True
            recommended = True
            critical = (
                f"具备明确复用价值：复现结果{zh_verdict}，且消融实验从统计学上验证了核心机制的有效性"
                f"（{'；'.join(ablation_gains) if ablation_gains else '各构件贡献方向一致'}），"
                f"确实解决了论文提出的问题，建议纳入知识库供后续 Agent 复用。"
            )
        else:
            value_decision = ValueDecision.CONDITIONAL
            solves = True
            recommended = False
            critical = (
                f"有条件保留：主实验已{zh_verdict}，但缺少充分的统计显著消融证据，暂建议谨慎评估后再决定是否入库。"
            )
            caveats.append("消融显著性证据尚不充分")
    else:
        # Below paper's reported number — distinguish "paper slightly exaggerated but insight statistically valid"
        # vs "paper's idea fundamentally fails"
        if stat_sig_ablation and (primary.delta_pct is not None and primary.delta_pct >= -8.0):
            value_decision = ValueDecision.CONDITIONAL
            solves = True
            recommended = True
            critical = (
                f"论文存在一定数值夸大/噪声过滤嫌疑（复现{gap_str}），但核心 Insight 具备统计学价值："
                f"{'；'.join(ablation_gains)}。方法本身确实在一定程度上利用了所提出的思想并显著优于消融基线，"
                f"可在标明真实收益边界的前提下纳入知识库作为有条件复用资源。"
            )
            caveats.append("绝对数值低于论文声称，但核心机制相对消融基线统计学显著")
        else:
            value_decision = ValueDecision.NOT_VALUABLE
            solves = False
            recommended = False
            critical = (
                f"直接否决：《{title}》复现结果明显不如论文声称{gap_str}，且未能提供统计学显著的消融增益。"
                f"该论文的 Core Idea/Insight 在严格控制变量的复现中经不起推敲，未真正解决其提出的问题，不建议写入知识库。"
            )
            caveats.append("主实验与统计显著性均未达到有效支撑标准")

    stat_summary = (
        f"主实验 {len(primary.repro_values)} seeds: mean={primary.repro_mean}, std={primary.repro_std}, "
        f"95% CI=[{primary.ci_low}, {primary.ci_high}]"
        + (f", p={primary.p_value}" if primary.p_value is not None else "")
        + (f"；消融显著性：{'；'.join(ablation_gains)}" if ablation_gains else "")
    )

    return ValueAssessment(
        comparison_verdict=verdict,
        one_line_summary=one_line,
        value_decision=value_decision,
        statistical_support=stat_summary,
        solves_claimed_problem=solves,
        critical_review=critical,
        recommended_for_kb=recommended,
        caveats=caveats,
    )
