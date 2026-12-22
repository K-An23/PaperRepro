"""Statistical comparison, ablation attribution audit, and strict value judgment."""

from __future__ import annotations

import math
import statistics
from scipy import stats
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
        raise ValueError(f"找不到 PDF 文件 {path}")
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
        result = "\n".join(chunks)[:max_chars].strip()
        if not result:
            raise ValueError("未检测到文字，请先进行 OCR")
        return result
    except Exception as exc:
        raise ValueError(f"无法读取 PDF {exc}") from exc


def compute_metric_stats(record: MetricRecord, match_tolerance_pct: float = 1.0) -> MetricRecord:
    """Compare with a fixed reported value. Never trust client-computed fields."""
    for field in ("repro_mean", "repro_std", "delta", "delta_pct", "p_value", "ci_low", "ci_high"):
        setattr(record, field, None)
    record.status = ComparisonVerdict.INCONCLUSIVE
    vals = record.repro_values
    n = len(vals)
    if record.seeds and (len(record.seeds) != n or len(set(record.seeds)) != n):
        raise ValueError("每个实测值需要一个不重复的种子")
    if not n:
        return record
    mean = statistics.fmean(vals)
    record.repro_mean = round(mean, 6)
    if n > 1:
        std = statistics.stdev(vals)
        record.repro_std = round(std, 6)
        if std > 0:
            half = stats.t.ppf(0.975, n - 1) * std / math.sqrt(n)
            record.ci_low, record.ci_high = round(mean - half, 6), round(mean + half, 6)
            if record.paper_value is not None:
                record.p_value = float(stats.ttest_1samp(vals, record.paper_value).pvalue)
    if record.paper_value is not None:
        delta = mean - record.paper_value
        aligned = delta if record.higher_is_better else -delta
        record.delta = round(delta, 6)
        if record.paper_value:
            record.delta_pct = round(aligned / abs(record.paper_value) * 100, 4)
        tolerance = abs(record.paper_value) * match_tolerance_pct / 100
        record.status = (
            ComparisonVerdict.SURPASSED
            if aligned > tolerance
            else ComparisonVerdict.BELOW
            if aligned < -tolerance
            else ComparisonVerdict.MATCHED
        )
    return record


def _compare(main, ablation):
    x, y = main.repro_values, ablation.repro_values
    if min(len(x), len(y)) < 3:
        return None
    if main.seeds or ablation.seeds:
        if set(main.seeds) != set(ablation.seeds):
            return None
        lookup = dict(zip(ablation.seeds, y))
        diffs = [v - lookup[k] for v, k in zip(x, main.seeds)]
        if not statistics.stdev(diffs):
            return None
        return float(stats.ttest_1samp(diffs, 0).pvalue), "配对 t"
    if not statistics.stdev(x) or not statistics.stdev(y):
        return None
    return float(stats.ttest_ind(x, y, equal_var=False).pvalue), "Welch（假定独立）"


def audit_ablations(metrics: list[MetricRecord]) -> AblationAudit:
    mains = [m for m in metrics if m.experiment_type == "main"]
    ablations = [m for m in metrics if m.experiment_type == "ablation"]
    controls = [m for m in metrics if m.experiment_type == "diagnostic"]
    diagnostics = [m.variant_name for m in controls]
    strong = bool(mains) and all(
        m.status in (ComparisonVerdict.MATCHED, ComparisonVerdict.SURPASSED) for m in mains
    )
    notes = []
    matches = []
    suspicious = False
    key = lambda m: (m.dataset, m.metric_name, m.higher_is_better)
    for main in mains:
        group = [a for a in ablations if key(a) == key(main)]
        if not group:
            notes.append(f"{main.metric_name} 缺少同数据集、同方向消融")
        if sum(key(m) == key(main) for m in mains) > 1:
            notes.append(f"{main.metric_name} 主方法不唯一，请按数据集或实验条件拆分")
            continue
        for ab in group:
            result = _compare(main, ab)
            label = f"{main.dataset} {main.metric_name} / {ab.variant_name}"
            if not result:
                if strong and main.seeds and set(main.seeds) == set(ab.seeds) and len(main.seeds) >= 3:
                    gap = statistics.fmean(main.repro_values) - statistics.fmean(ab.repro_values)
                    suspicious |= (gap if main.higher_is_better else -gap) <= abs(main.repro_mean) * 0.008
                notes.append(f"{label} 证据不足，检查重复次数、种子或方差")
                continue
            delta = statistics.fmean(main.repro_values) - statistics.fmean(ab.repro_values)
            gain = delta if main.higher_is_better else -delta
            matches.append((label, gain, *result))
            if strong and gain <= abs(main.repro_mean) * 0.008:
                suspicious = True
    if len(matches) < len(ablations):
        notes.append("存在无法比较的消融项")
    valid = bool(matches) and not notes
    for label, gain, p, method in matches:
        adjusted = min(1.0, p * len(matches))
        notes.append(f"{label} 收益 {gain:+.5g}，{method} 校正 p={adjusted:.4g}")
        valid &= gain > 0 and adjusted < 0.05
    if suspicious:
        notes.append("主实验接近或超过参考值，但部分组件收益很小或反向，归因待核验")
    findings = []
    for control in controls:
        reference = [m for m in mains if key(m) == key(control)]
        result = _compare(reference[0], control) if len(reference) == 1 else None
        label = f"{control.variant_name}（{control.notes}）" if control.notes else control.variant_name
        if not result:
            findings.append(label + " 缺少可比较的观测或差值方差，暂不能判断")
            continue
        p, method = result
        adjusted = min(1.0, p * len(controls))
        delta = statistics.fmean(reference[0].repro_values) - statistics.fmean(control.repro_values)
        gain = delta if control.higher_is_better else -delta
        outcome = "差异未达显著" if adjusted >= 0.05 else ("主实验占优" if gain > 0 else "对照占优")
        findings.append(f"{label} 主实验收益 {gain:+.5g}，{method} 校正 p={adjusted:.4g}，{outcome}")
    return AblationAudit(
        root_cause_finding="。".join(findings),
        main_strong=strong,
        ablation_consistent=valid and not suspicious,
        suspicious_discrepancy=suspicious,
        diagnosis="。".join(notes) or "缺少主实验",
        extra_ablations_proposed=[
            "固定划分、模板和训练步数，仅关闭目标组件",
            "使用参数量和计算量相当的替代模块作对照",
            "增加配对种子并复核早停和数据泄漏",
        ]
        if suspicious
        else [],
        extra_ablations_executed=diagnostics,
    )


def evaluate_paper_value(
    title: str, metrics: list[MetricRecord], ablation_audit: AblationAudit
) -> ValueAssessment:
    mains = [m for m in metrics if m.experiment_type == "main"]
    statuses = {m.status for m in mains}
    verdict = next(iter(statuses)) if len(statuses) == 1 else ComparisonVerdict.INCONCLUSIVE
    text = {
        ComparisonVerdict.MATCHED: "持平",
        ComparisonVerdict.SURPASSED: "超越",
        ComparisonVerdict.BELOW: "不如",
        ComparisonVerdict.INCONCLUSIVE: "缺参考值",
    }
    lines = [f"{m.dataset} {m.metric_name} {text[m.status]}（{m.repro_mean} / {m.paper_value}）"
             if m.paper_value is not None else f"{m.dataset} {m.metric_name} 实测 {m.repro_mean}，缺少精确论文值，无法判定差距"
             for m in mains]
    audit = ablation_audit
    supported = audit.ablation_consistent and all(m.paper_value is not None for m in mains)
    decision = ValueDecision.CONDITIONAL
    review = "现有证据不足以验证核心机制，暂不推荐复用。"
    if audit.suspicious_discrepancy:
        decision = ValueDecision.NOT_VALUABLE
        review = "当前消融不足以支持核心归因，先执行补充诊断。"
    elif supported:
        decision = ValueDecision.VALUABLE if audit.main_strong else ValueDecision.CONDITIONAL
        review = "消融对比支持当前设置下的组件收益，仍需核对任务定义和适用范围。"
    elif audit.ablation_consistent:
        review = "当前设置下的消融对比支持组件收益，缺少论文精确参考值，尚不能判断是否达到原文水平。"
    if audit.root_cause_finding:
        review = (
            ("原消融不足以支持核心归因。" if not supported else review)
            + audit.root_cause_finding
            + "。补充对照只反映当前设置中的差异。"
        )
    return ValueAssessment(
        comparison_verdict=verdict,
        one_line_summary="，".join(lines) or "尚未获得主实验",
        value_decision=decision,
        solves_claimed_problem=True if supported else None,
        recommended_for_kb=supported,
        critical_review=review,
        statistical_support=audit.diagnosis,
        caveats=["指标与论文固定参考值比较，消融按双侧检验及 Bonferroni 校正。"]
        + ([] if supported else ["尚不能据此推断机制有效性"]),
    )
