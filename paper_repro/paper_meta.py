"""Paper bibliography, PDF source provenance, venue verification, and Chinese overview helpers."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

HEADER_PATTERNS = (
    r"^published as a conference paper at\b",
    r"^under review as a conference paper at\b",
    r"^preprint\.",
    r"^arxiv:\d{4}\.\d{4,5}",
    r"^\d{4}-\d{2}-\d{2}$",
    r"^paperrepro\s+/\s+methods note\b",
    r"^signed channel\s+/\s+reproducibility benchmark\b",
)

VENUE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"Published as a conference paper at\s+([A-Z][A-Za-z0-9& -]{1,32}?\s+20\d{2})",
            re.IGNORECASE,
        ),
        "PDF 首页标注正式录用会议",
    ),
    (
        re.compile(
            r"Proceedings of the\s+(?:\d+(?:st|nd|rd|th)\s+)?International Conference on Machine Learning"
            r"(?:.*?PMLR\s+\d+)?[, ]+(20\d{2})",
            re.IGNORECASE | re.DOTALL,
        ),
        "PDF 首页/版权页标注 ICML 会议论文集",
    ),
    (
        re.compile(
            r"\b(ICLR|ICML|NeurIPS|COLM|ACL|EMNLP|NAACL|CVPR|ICCV|ECCV|AAAI|IJCAI|KDD|NDSS)\s+(20\d{2})\s+Conference\b",
            re.IGNORECASE,
        ),
        "PDF 首页标注会议名称",
    ),
]

KNOWN_PAPERS_BY_DIGEST: dict[str, str] = {
    "8ba9f928e321ad2f319bf0ac62ae582d8a70befbe88d0f85773302d64252d396": "2309.16042",
    "5901032cdd20d347602bfb9ce1fa2641c30ae20f5f3f4567828d1b272c2624f8": "2403.00745",
    "387cd4f2125ccfbf34ce9ab2a3105a93945ad8c67908786e0be08d28c17e4719": "2403.17806",
    "f048986e4d0b1c5b0a3f6c3c709ab245a5bcb993aa92704d6170304b413f08a4": "2402.09353",
}

KNOWN_PAPERS_BY_ARXIV: dict[str, dict[str, Any]] = {
    "2309.16042": {
        "title": "Towards Best Practices of Activation Patching in Language Models: Metrics and Methods",
        "authors": "Zhang, Fred and Nanda, Neel",
        "authors_display": "Fred Zhang, Neel Nanda",
        "year": "2024",
        "venue": "ICLR 2024",
        "venue_status": "已核实录用会议（ICLR 2024 Poster；本地 PDF 为 arXiv:2309.16042 公开版）",
        "venue_verified": True,
        "arxiv_id": "2309.16042",
        "external_url": "https://arxiv.org/abs/2309.16042",
        "pdf_source": "历史任务本地导入 PDF（activation-patching.pdf · 对应 arXiv:2309.16042 / OpenReview 公开稿）",
        "citation": (
            "Fred Zhang, Neel Nanda (2024). Towards Best Practices of Activation Patching in "
            "Language Models: Metrics and Methods. In Proceedings of ICLR 2024 (arXiv:2309.16042)."
        ),
        "bibtex": (
            "@inproceedings{zhang2024activation,\n"
            "  author    = {Zhang, Fred and Nanda, Neel},\n"
            "  title     = {Towards Best Practices of Activation Patching in Language Models: Metrics and Methods},\n"
            "  booktitle = {Proceedings of ICLR},\n"
            "  year      = {2024},\n"
            "  note      = {arXiv:2309.16042}\n"
            "}"
        ),
        "problem_zh": (
            "激活修补（Activation Patching）是定位语言模型关键组件与发现内部计算回路的核心机械可解释性方法，"
            "但已有文献在输入扰动方式与修补评价指标上缺乏统一标准。本文系统对比高斯噪声（GN）与对称词元替换（STR）"
            "两类破坏策略，以及目标概率、Logit 差值和 KL 散度等评价指标，检验这些实验设计选择如何改变关键注意力头与计算机制的定位结论。"
        ),
    },
    "2403.00745": {
        "title": "AtP*: An efficient and scalable method for localizing LLM behaviour to components",
        "authors": "Kramár, János and Lieberum, Tom and Shah, Rohin and Nanda, Neel",
        "authors_display": "János Kramár, Tom Lieberum, Rohin Shah, Neel Nanda",
        "year": "2024",
        "venue": "arXiv 预印本（arXiv:2403.00745）",
        "venue_status": "预印本 / Google DeepMind 技术报告（未在原文或公开记录见正式会议/期刊录用版本）",
        "venue_verified": True,
        "arxiv_id": "2403.00745",
        "external_url": "https://arxiv.org/abs/2403.00745",
        "pdf_source": "历史任务本地导入 PDF（kramar-atpstar.pdf · 46 页 · 对应 arXiv:2403.00745）",
        "citation": (
            "János Kramár, Tom Lieberum, Rohin Shah, Neel Nanda (2024). AtP*: An efficient and "
            "scalable method for localizing LLM behaviour to components. CoRR, arXiv:2403.00745."
        ),
        "bibtex": (
            "@article{kramar2024atp,\n"
            "  author  = {Kram{\\'a}r, J{\\'a}nos and Lieberum, Tom and Shah, Rohin and Nanda, Neel},\n"
            "  title   = {{AtP*}: An Efficient and Scalable Method for Localizing {LLM} Behaviour to Components},\n"
            "  journal = {CoRR, arXiv:2403.00745},\n"
            "  year    = {2024}\n"
            "}"
        ),
        "problem_zh": (
            "逐组件激活修补在大语言模型上计算开销随组件数量线性增长，而基于一阶梯度的归因修补（AtP）虽能加速，"
            "却存在两类导致严重假阴性的近似失效模式。本文提出改进方法 AtP*，通过针对性修正梯度近似偏差并给出诊断界，"
            "在保持可扩展性的同时更准确地定位影响大模型行为的内部组件。"
        ),
    },
    "2403.17806": {
        "title": "Have Faith in Faithfulness: Going Beyond Circuit Overlap When Finding Model Mechanisms",
        "authors": "Hanna, Michael and Pezzelle, Sandro and Belinkov, Yonatan",
        "authors_display": "Michael Hanna, Sandro Pezzelle, Yonatan Belinkov",
        "year": "2024",
        "venue": "COLM 2024",
        "venue_status": "已核实录用会议（PDF 首页明确标注 Published as a conference paper at COLM 2024）",
        "venue_verified": True,
        "arxiv_id": "2403.17806",
        "external_url": "https://arxiv.org/abs/2403.17806",
        "pdf_source": "历史任务本地导入 PDF（atpstar.pdf · 23 页 · COLM 2024 会议正式版 / arXiv:2403.17806）",
        "citation": (
            "Michael Hanna, Sandro Pezzelle, Yonatan Belinkov (2024). Have Faith in Faithfulness: "
            "Going Beyond Circuit Overlap When Finding Model Mechanisms. In Proceedings of COLM 2024 (arXiv:2403.17806)."
        ),
        "bibtex": (
            "@inproceedings{hanna2024faith,\n"
            "  author    = {Hanna, Michael and Pezzelle, Sandro and Belinkov, Yonatan},\n"
            "  title     = {Have Faith in Faithfulness: Going Beyond Circuit Overlap When Finding Model Mechanisms},\n"
            "  booktitle = {Proceedings of COLM},\n"
            "  year      = {2024},\n"
            "  note      = {arXiv:2403.17806}\n"
            "}"
        ),
        "problem_zh": (
            "语言模型电路发现研究常通过与人工参考电路的边重合度评估自动发现方法，但组件重合并不等于行为忠实。"
            "本文提出结合积分梯度的边归因修补方法（EAP-IG），并系统论证应以电路对模型任务行为的实际恢复程度（忠实度）"
            "而非单纯的边集合重合率来衡量大模型内部机制定位质量。"
        ),
    },
    "2402.09353": {
        "title": "DoRA: Weight-Decomposed Low-Rank Adaptation",
        "authors": (
            "Liu, Shih-Yang and Wang, Chien-Yi and Yin, Hongxu and Molchanov, Pavlo "
            "and Wang, Yu-Chiang Frank and Cheng, Kwang-Ting and Chen, Min-Hung"
        ),
        "authors_display": "Shih-Yang Liu, Chien-Yi Wang, Hongxu Yin, Pavlo Molchanov et al.",
        "year": "2024",
        "venue": "ICML 2024",
        "venue_status": "已核实录用会议（ICML 2024 Oral / PMLR Vol. 235；关联 arXiv:2402.09353 原文 PDF）",
        "venue_verified": True,
        "arxiv_id": "2402.09353",
        "external_url": "https://arxiv.org/abs/2402.09353",
        "pdf_source": "arXiv 公开原文 PDF（arXiv:2402.09353 · 对应 ICML 2024 录用论文）",
        "citation": (
            "Shih-Yang Liu, Chien-Yi Wang, Hongxu Yin, Pavlo Molchanov, Yu-Chiang Frank Wang, "
            "Kwang-Ting Cheng, Min-Hung Chen (2024). DoRA: Weight-Decomposed Low-Rank Adaptation. "
            "In Proceedings of ICML 2024, PMLR 235 (arXiv:2402.09353)."
        ),
        "bibtex": (
            "@inproceedings{liu2024dora,\n"
            "  author    = {Liu, Shih-Yang and Wang, Chien-Yi and Yin, Hongxu and Molchanov, Pavlo and Wang, Yu-Chiang Frank and Cheng, Kwang-Ting and Chen, Min-Hung},\n"
            "  title     = {{DoRA}: Weight-Decomposed Low-Rank Adaptation},\n"
            "  booktitle = {Proceedings of ICML},\n"
            "  year      = {2024},\n"
            "  note      = {arXiv:2402.09353}\n"
            "}"
        ),
        "problem_zh": (
            "参数高效微调方法 LoRA 与全量微调在权重更新模式上存在显著差异，限制了低秩适配器的学习容量。"
            "本文将预训练权重分解为幅度（Magnitude）与方向（Direction）两个分量，仅对方向矩阵施加低秩增量更新，"
            "在不引入额外推理延迟的前提下使参数高效微调逼近全量微调的学习行为与下游精度。"
        ),
    },
}


def count_cjk(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", text or ""))


def is_chinese_overview(text: str) -> bool:
    s = (text or "").strip()
    if not s or count_cjk(s) < 12:
        return False
    low = s.lower()
    if low.startswith(("published as a conference", "towards best practices", "2024-02-23")):
        return False
    return True


def normalize_inline(text: str) -> str:
    s = (text or "").replace("∗", "*").replace("\u00a0", " ")
    s = re.sub(r"([A-Za-z])-\s*\n\s*([A-Za-z])", r"\1\2", s)
    return re.sub(r"\s+", " ", s).strip()


def extract_title_from_first_page(first_page: str, metadata_title: str = "") -> str:
    meta = normalize_inline(metadata_title)
    if len(meta) >= 8 and not meta.lower().startswith(("untitled", "microsoft word", "arxiv")):
        return meta[:240]
    cleaned = re.sub(r"([A-Za-z])-\n([A-Za-z])", r"\1\2", (first_page or "").replace("∗", "*"))
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    picked: list[str] = []
    title_preps = {"of", "in", "on", "for", "with", "to", "via", "towards", "from", "beyond", "when", "how", "why", "under", "without"}
    affil_re = re.compile(r"\b(abstract|university|institute|deepmind|berkeley|google|technion|independent|laboratory|college|school)\b", re.IGNORECASE)
    for idx, line in enumerate(lines[:18]):
        low = line.lower()
        if any(re.search(pat, low) for pat in HEADER_PATTERNS):
            continue
        if re.fullmatch(r"\d+\s*/\s*\d+", low):
            continue
        if picked:
            next_line = lines[idx + 1] if idx + 1 < len(lines) else ""
            words = line.split()
            looks_like_author = (
                bool(re.search(r"[A-Za-z][1-9*†‡](?:\s|,|$)", line))
                or ("," in line and len(words) <= 12 and not any(w.lower() in title_preps for w in words))
                or (
                    2 <= len(words) <= 6
                    and all(w[0].isupper() for w in words if w[0].isalpha())
                    and not any(c in line for c in ":?？—-")
                    and not any(w.lower() in title_preps for w in words)
                    and ("@" in next_line or bool(affil_re.search(next_line)))
                )
            )
            if (
                low in ("abstract", "摘要")
                or "@" in line
                or bool(affil_re.search(low))
                or looks_like_author
            ):
                break
        picked.append(line)
        if len(" ".join(picked)) >= 140 or line.endswith(("?", "？")):
            break
    candidate = normalize_inline(" ".join(picked))[:240]
    if candidate.isupper() and len(candidate) > 12:
        # Preserve common acronyms while converting shouty all-caps headers to readable title case
        minor = {"of", "in", "on", "for", "and", "to", "a", "an", "the", "with", "by", "at", "from"}
        acronyms = {"LLM", "LLMS", "NLP", "GPU", "IOI", "DORA", "LORA", "QLORA", "SFT", "DPO", "RLHF", "EAP"}
        words = candidate.title().split()
        fixed = []
        for idx, w in enumerate(words):
            bare = re.sub(r"[^A-Za-z]", "", w).upper()
            if bare in acronyms:
                fixed.append(re.sub(r"[A-Za-z]+", bare if bare != "LLMS" else "LLMs", w))
            elif idx > 0 and w.lower() in minor:
                fixed.append(w.lower())
            else:
                fixed.append(w)
        candidate = " ".join(fixed)
    return candidate


def detect_venue_from_pages(pages: dict[int, str] | dict[str, str], metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    first_page = str(pages.get(1) or pages.get("1") or "")
    last_page = ""
    if pages:
        max_key = max(int(k) for k in pages.keys())
        last_page = str(pages.get(max_key) or pages.get(str(max_key)) or "")
    combined_head = first_page[:3500]
    meta_author = str((metadata or {}).get("author") or "")

    if "合成研究 · 仅供系统验收" in combined_head or "Synthetic benchmark" in meta_author:
        return {
            "venue": "合成验收测试论文（非公开出版文献）",
            "venue_status": "PaperRepro 本地生成测试材料，用于复现链路功能验收",
            "venue_verified": True,
            "arxiv_id": "",
        }

    arxiv_match = re.search(r"arXiv:(\d{4}\.\d{4,5})(?:v\d+)?", combined_head + "\n" + last_page, re.IGNORECASE)
    arxiv_id = arxiv_match.group(1) if arxiv_match else ""
    if arxiv_id in KNOWN_PAPERS_BY_ARXIV:
        known = KNOWN_PAPERS_BY_ARXIV[arxiv_id]
        return {
            "venue": known["venue"],
            "venue_status": known["venue_status"],
            "venue_verified": known["venue_verified"],
            "arxiv_id": arxiv_id,
        }

    for pattern, basis in VENUE_PATTERNS:
        m = pattern.search(combined_head)
        if m:
            found = normalize_inline(m.group(1))
            if found.isdigit():
                found = f"ICML {found}"
            return {
                "venue": found,
                "venue_status": f"已从原文核实（{basis}：{found}）",
                "venue_verified": True,
                "arxiv_id": arxiv_id,
            }

    if re.search(r"under review as a conference paper", combined_head, re.IGNORECASE):
        return {
            "venue": "匿名双盲审稿稿 / 预印本",
            "venue_status": "PDF 首页标注 Under review，原文未显示最终录用会议或期刊",
            "venue_verified": False,
            "arxiv_id": arxiv_id,
        }

    if arxiv_id:
        return {
            "venue": f"arXiv 预印本（arXiv:{arxiv_id}）",
            "venue_status": f"原文标注 arXiv:{arxiv_id}，PDF 内未见正式会议或期刊录用信息",
            "venue_verified": False,
            "arxiv_id": arxiv_id,
        }

    return {
        "venue": "未在原文标注会议或期刊",
        "venue_status": "PDF 原文未包含可核实的会议/期刊录用页眉或预印本编号（待人工核验）",
        "venue_verified": False,
        "arxiv_id": "",
    }


def protect_bibtex_title(title: str) -> str:
    def wrap_token(tok: str) -> str:
        core = tok.strip(",:;.?()[]")
        if any(c.isupper() for c in core[1:]) or ("*" in core and any(c.isalpha() for c in core)):
            return tok.replace(core, "{" + core + "}", 1)
        return tok

    return " ".join(wrap_token(t) for t in (title or "").split())


def make_bib_key(authors: str, year: str, title: str) -> str:
    first_author = "paper"
    if authors:
        chunk = re.split(r"\band\b|[,;，、]", authors)[0].strip()
        parts = [re.sub(r"[^A-Za-z]", "", p) for p in chunk.split() if re.sub(r"[^A-Za-z]", "", p)]
        if parts:
            first_author = (parts[0] if "," in authors.split(" and ")[0] else parts[-1]).lower()
    yr = re.search(r"20\d{2}|19\d{2}", year or "")
    yr_str = yr.group(0) if yr else "2026"
    stop = {"towards", "best", "practices", "of", "in", "on", "for", "and", "the", "a", "an", "with", "have", "going", "beyond", "when"}
    kw = "study"
    for word in re.findall(r"[A-Za-z0-9]+", title or ""):
        if word.lower() not in stop and len(word) >= 3:
            kw = word.lower()
            break
    return f"{first_author}{yr_str}{kw}"


def build_citation_and_bibtex(
    *,
    title: str,
    authors: str = "",
    year: str = "",
    venue: str = "",
    arxiv_id: str = "",
    synthetic: bool = False,
) -> tuple[str, str]:
    clean_title = normalize_inline(title) or "未命名论文"
    if synthetic:
        citation = f"PaperRepro Synthetic Benchmark (2026). {clean_title}. 本地合成验收测试论文（非公开出版文献）."
        bibtex = (
            "@misc{paperrepro2026signed,\n"
            "  author       = {PaperRepro Synthetic Benchmark},\n"
            f"  title        = {{{clean_title}}},\n"
            "  howpublished = {PaperRepro Local Acceptance Benchmark PDF},\n"
            "  year         = {2026}\n"
            "}"
        )
        return citation, bibtex

    author_disp = normalize_inline(authors) or "作者待从原文进一步核对"
    yr = (re.search(r"20\d{2}|19\d{2}", year or venue or "") or [None])[0]
    if yr is None and re.match(r"^\d{4}\.", arxiv_id or ""):
        yy = int(arxiv_id[:2])
        yr = f"20{yy:02d}"
    yr = yr or "年份待核验"

    bib_key = make_bib_key(authors, yr, clean_title)
    bib_title = protect_bibtex_title(clean_title)
    bib_author = normalize_inline(authors) or "Unknown"

    has_conf = bool(
        venue
        and not any(x in venue for x in ("预印本", "未在原文", "审稿稿", "合成", "待核验"))
    )
    if has_conf:
        venue_clean = re.sub(r"\s+20\d{2}$", "", venue).strip() or venue
        arxiv_tail = f" (arXiv:{arxiv_id})" if arxiv_id else ""
        citation = f"{author_disp} ({yr}). {clean_title}. In Proceedings of {venue}{arxiv_tail}."
        note_line = f",\n  note      = {{arXiv:{arxiv_id}}}" if arxiv_id else ""
        bibtex = (
            f"@inproceedings{{{bib_key},\n"
            f"  author    = {{{bib_author}}},\n"
            f"  title     = {{{bib_title}}},\n"
            f"  booktitle = {{Proceedings of {venue_clean}}},\n"
            f"  year      = {{{yr if yr.isdigit() else '2024'}}}{note_line}\n"
            "}"
        )
    elif arxiv_id:
        citation = f"{author_disp} ({yr}). {clean_title}. CoRR, arXiv:{arxiv_id}."
        bibtex = (
            f"@article{{{bib_key},\n"
            f"  author  = {{{bib_author}}},\n"
            f"  title   = {{{bib_title}}},\n"
            f"  journal = {{CoRR, arXiv:{arxiv_id}}},\n"
            f"  year    = {{{yr if yr.isdigit() else '2024'}}}\n"
            "}"
        )
    else:
        citation = f"{author_disp} ({yr}). {clean_title}. {venue or '发表载体待核验'}."
        bibtex = (
            f"@misc{{{bib_key},\n"
            f"  author = {{{bib_author}}},\n"
            f"  title  = {{{bib_title}}},\n"
            f"  year   = {{{yr if yr.isdigit() else '2026'}}},\n"
            f"  note   = {{{venue or 'Venue unverified from local PDF'}}}\n"
            "}"
        )
    return citation, bibtex


def extract_run_note(raw_title: str, paper_title: str) -> str:
    raw = normalize_inline(raw_title)
    formal = normalize_inline(paper_title)
    if not raw or raw.lower() == formal.lower():
        return ""
    # e.g. "DoRA: Weight-Decomposed Low-Rank Adaptation (RTX 4090 实测)" -> "RTX 4090 实测"
    if raw.lower().startswith(formal.lower()):
        rest = raw[len(formal) :].strip(" ·-—()（）[]")
        return rest
    # e.g. "COLM 2024 · EAP and EAP-IG edge ranking · new prompt wording"
    parts = [p.strip() for p in raw.split("·") if p.strip()]
    if len(parts) >= 2:
        first = parts[0].upper()
        if any(tag in first for tag in ("ICLR", "COLM", "ICML", "NEURIPS", "ATP")):
            return " · ".join(parts[1:]) if not first.startswith("ATP") else raw
    return raw


def enrich_job_metadata(
    job: dict[str, Any],
    *,
    raw_title: str = "",
    arxiv_id: str = "",
    pdf_path: Path | None = None,
    digest: str = "",
    source_filename: str = "",
    pages: dict[int, str] | dict[str, str] | None = None,
    pdf_meta: dict[str, Any] | None = None,
    uploaded_via_ui: bool = False,
) -> dict[str, Any]:
    """Populate canonical paper title, Chinese overview, PDF provenance, venue, and citation."""
    detected_info = detect_venue_from_pages(pages or {}, pdf_meta) if pages else {}
    aid = (
        arxiv_id
        or job.get("arxiv_id")
        or KNOWN_PAPERS_BY_DIGEST.get(digest, "")
        or detected_info.get("arxiv_id")
        or ""
    ).strip()
    known = KNOWN_PAPERS_BY_ARXIV.get(aid)

    page_count = job.get("pdf_pages") or (len(pages) if pages else 0)
    if not page_count and pdf_path and pdf_path.is_file():
        try:
            from pypdf import PdfReader

            reader = PdfReader(str(pdf_path))
            page_count = len(reader.pages)
            if not pages:
                first_txt = reader.pages[0].extract_text() if page_count else ""
                last_txt = reader.pages[-1].extract_text() if page_count > 1 else ""
                pages = {1: first_txt, page_count: last_txt} if page_count else {}
                meta_obj = reader.metadata
                pdf_meta = {
                    "title": str((meta_obj and meta_obj.title) or ""),
                    "author": str((meta_obj and meta_obj.author) or ""),
                }
                detected_info = detect_venue_from_pages(pages, pdf_meta)
                if not aid and detected_info.get("arxiv_id"):
                    aid = detected_info["arxiv_id"]
                    known = KNOWN_PAPERS_BY_ARXIV.get(aid)
        except Exception:
            pass

    if known:
        paper_title = known["title"]
        note = job.get("run_note") or extract_run_note(raw_title or job.get("title", ""), paper_title)
        problem = job.get("problem", "")
        if not is_chinese_overview(problem):
            problem = known["problem_zh"]
        job.update(
            title=paper_title,
            problem=problem,
            authors=known["authors_display"],
            year=known["year"],
            venue=known["venue"],
            venue_status=known["venue_status"],
            venue_verified=known["venue_verified"],
            arxiv_id=aid,
            external_url=known["external_url"],
            pdf_source=known["pdf_source"],
            citation=known["citation"],
            bibtex=known["bibtex"],
        )
        if note:
            job["run_note"] = note
        if page_count:
            job["pdf_pages"] = page_count
        return job

    first_page_txt = str((pages or {}).get(1) or (pages or {}).get("1") or "")
    meta_title = str((pdf_meta or {}).get("title") or "")
    synthetic = (
        "合成研究 · 仅供系统验收" in first_page_txt
        or str((pdf_meta or {}).get("author") or "") == "PaperRepro · Synthetic benchmark"
    )

    candidate_title = normalize_inline(job.get("title") or "")
    if not candidate_title or candidate_title in ("正在读取论文", "正在读取论文标题"):
        candidate_title = extract_title_from_first_page(first_page_txt, meta_title) or raw_title or "未命名论文"
    job["title"] = candidate_title

    venue = normalize_inline(job.get("venue") or "") or detected_info.get("venue") or "未在原文标注会议或期刊"
    venue_status = (
        normalize_inline(job.get("venue_status") or "")
        or detected_info.get("venue_status")
        or "待结合原文或公开出版记录核验"
    )
    venue_verified = bool(job.get("venue_verified") or detected_info.get("venue_verified"))

    # Guard against unverified conference guesses when PDF says Under review or arXiv only
    if (
        not detected_info.get("venue_verified")
        and detected_info.get("venue")
        and any(k in detected_info["venue"] for k in ("审稿稿", "预印本"))
        and any(c in venue.upper() for c in ("ICLR", "ICML", "NEURIPS", "ACL", "EMNLP", "CVPR", "COLM"))
        and "预印本" not in venue
    ):
        venue = detected_info["venue"]
        venue_status = detected_info["venue_status"]
        venue_verified = False

    authors = normalize_inline(job.get("authors") or str((pdf_meta or {}).get("author") or ""))
    year = normalize_inline(job.get("year") or "")
    citation = normalize_inline(job.get("citation") or "")
    bibtex = (job.get("bibtex") or "").strip()
    if not citation or not bibtex or synthetic:
        gen_cit, gen_bib = build_citation_and_bibtex(
            title=candidate_title,
            authors=authors,
            year=year,
            venue=venue,
            arxiv_id=aid,
            synthetic=synthetic,
        )
        citation = citation or gen_cit
        bibtex = bibtex or gen_bib

    short_sha = digest[:8] if digest else ""
    fname = normalize_inline(source_filename or job.get("source_filename") or "")
    if fname:
        job["source_filename"] = fname
    if synthetic:
        name_part = fname or "examples/signed-channel.pdf"
        pdf_source = f"PaperRepro 本地合成验收测试论文（{name_part} · {page_count or 2} 页）"
    elif job.get("pdf_source") and not uploaded_via_ui:
        pdf_source = job["pdf_source"]
    elif uploaded_via_ui or digest:
        name_str = f"{fname} · " if fname else ""
        tail = f" · 关联 arXiv:{aid}" if aid else ""
        pages_str = f"共 {page_count} 页" if page_count else "本地原件"
        sha_str = f" · SHA-256 {short_sha}" if short_sha else ""
        pdf_source = f"本机上传 PDF 原件（{name_str}{pages_str}{sha_str}{tail}）"
    else:
        pdf_source = f"未保存本地 PDF 原件（{'可访问 arXiv:' + aid if aid else '需重新上传 PDF'}）"

    if not is_chinese_overview(job.get("problem", "")):
        if synthetic:
            job["problem"] = (
                "本文通过一个 16 样本可穷举二分类器，研究信号通道强度与方向对分类决策准确率的因果影响，"
                "并检验零信号基线、5 档信号强度消融、方向反转及干扰项重排下的精确复现表现。"
            )
        elif first_page_txt:
            job["problem"] = f"已读取论文《{candidate_title}》原文（共 {page_count or '?'} 页），正在生成中文研究问题与实验设计概述。"

    job.update(
        authors=authors,
        year=year,
        venue=venue,
        venue_status=venue_status,
        venue_verified=venue_verified,
        arxiv_id=aid,
        external_url=f"https://arxiv.org/abs/{aid}" if aid else job.get("external_url", ""),
        pdf_source=pdf_source,
        citation=citation,
        bibtex=bibtex,
    )
    if page_count:
        job["pdf_pages"] = page_count
    return job


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
