"""Paper bibliography, PDF source provenance, venue verification, and Chinese overview helpers."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from html import unescape
from pathlib import Path
from urllib.parse import quote

import httpx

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
]

KNOWN_PAPERS_BY_DIGEST: dict[str, str] = {
    "8ba9f928e321ad2f319bf0ac62ae582d8a70befbe88d0f85773302d64252d396": "2309.16042",
    "5901032cdd20d347602bfb9ce1fa2641c30ae20f5f3f4567828d1b272c2624f8": "2403.00745",
    "387cd4f2125ccfbf34ce9ab2a3105a93945ad8c67908786e0be08d28c17e4719": "2403.17806",
    "f048986e4d0b1c5b0a3f6c3c709ab245a5bcb993aa92704d6170304b413f08a4": "2402.09353",
}

KNOWN_PAPERS_BY_ARXIV = {
    "2309.16042": {
        "title": "Towards Best Practices of Activation Patching in Language Models: Metrics and Methods",
        "authors": "Zhang, Fred and Nanda, Neel",
        "authors_display": "Fred Zhang, Neel Nanda",
        "year": "2024",
        "venue": "ICLR 2024",
        "problem_zh": "激活修补（Activation "
        "Patching）是定位语言模型关键组件与发现内部计算回路的核心机械可解释性方法，但已有文献在输入扰动方式与修补评价指标上缺乏统一标准。本文系统对比高斯噪声（GN）与对称词元替换（STR）两类破坏策略，以及目标概率、Logit "
        "差值和 KL 散度等评价指标，检验这些实验设计选择如何改变关键注意力头与计算机制的定位结论。",
        "url": "https://proceedings.iclr.cc/paper_files/paper/2024/hash/06a52a54c8ee03cd86771136bc91eb1f-Abstract-Conference.html",
        "book": "The Twelfth International Conference on Learning Representations",
        "version": "v2",
    },
    "2403.00745": {
        "title": "AtP*: An efficient and scalable method for localizing LLM behaviour to components",
        "authors": "Kramár, János and Lieberum, Tom and Shah, Rohin and Nanda, Neel",
        "authors_display": "János Kramár, Tom Lieberum, Rohin Shah, Neel Nanda",
        "year": "2024",
        "venue": "arXiv 预印本（arXiv:2403.00745）",
        "problem_zh": "逐组件激活修补在大语言模型上计算开销随组件数量线性增长，而基于一阶梯度的归因修补（AtP）虽能加速，却存在两类导致严重假阴性的近似失效模式。本文提出改进方法 "
        "AtP*，通过针对性修正梯度近似偏差并给出诊断界，在保持可扩展性的同时更准确地定位影响大模型行为的内部组件。",
        "url": "https://arxiv.org/abs/2403.00745",
        "version": "v1",
    },
    "2403.17806": {
        "title": "Have Faith in Faithfulness: Going Beyond Circuit Overlap When Finding Model Mechanisms",
        "authors": "Hanna, Michael and Pezzelle, Sandro and Belinkov, Yonatan",
        "authors_display": "Michael Hanna, Sandro Pezzelle, Yonatan Belinkov",
        "year": "2024",
        "venue": "COLM 2024",
        "problem_zh": "语言模型电路发现研究常通过与人工参考电路的边重合度评估自动发现方法，但组件重合并不等于行为忠实。本文提出结合积分梯度的边归因修补方法（EAP-IG），并系统论证应以电路对模型任务行为的实际恢复程度（忠实度）而非单纯的边集合重合率来衡量大模型内部机制定位质量。",
        "url": "https://openreview.net/forum?id=TZ0CCGDcuT",
        "book": "First Conference on Language Modeling",
        "version": "v2",
    },
    "2402.09353": {
        "title": "DoRA: Weight-Decomposed Low-Rank Adaptation",
        "authors": "Liu, Shih-Yang and Wang, Chien-Yi and Yin, Hongxu and Molchanov, "
        "Pavlo and Wang, Yu-Chiang Frank and Cheng, Kwang-Ting and Chen, "
        "Min-Hung",
        "authors_display": "Shih-Yang Liu, Chien-Yi Wang, Hongxu Yin, Pavlo "
        "Molchanov, Yu-Chiang Frank Wang, Kwang-Ting Cheng, "
        "Min-Hung Chen",
        "year": "2024",
        "venue": "ICML 2024",
        "problem_zh": "参数高效微调方法 LoRA "
        "与全量微调在权重更新模式上存在显著差异，限制了低秩适配器的学习容量。本文将预训练权重分解为幅度（Magnitude）与方向（Direction）两个分量，仅对方向矩阵施加低秩增量更新，在不引入额外推理延迟的前提下使参数高效微调逼近全量微调的学习行为与下游精度。",
        "url": "https://proceedings.mlr.press/v235/liu24bn.html",
        "book": "Proceedings of the 41st International Conference on Machine Learning",
        "version": "v6",
        "extras": {
            "volume": "235",
            "pages": "32100--32121",
            "publisher": "PMLR",
            "series": "Proceedings of Machine Learning Research",
        },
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
    if "正在生成中文" in s or "等待生成中文" in s:
        return False
    return count_cjk(s) >= len(re.findall(r"[a-zA-Z]{2,}", s))


def normalize_inline(text: str) -> str:
    s = (text or "").replace("∗", "*").replace("\u00a0", " ")
    s = re.sub(r"([A-Za-z])-\s*\n\s*([A-Za-z])", r"\1\2", s)
    return re.sub(r"\s+", " ", s).strip()


def extract_title_from_first_page(first_page: str, metadata_title: str = "") -> str:
    meta = normalize_inline(metadata_title)
    if (
        len(meta) >= 8
        and identity(meta) in identity(first_page[:2200])
        and not meta.lower().startswith(("untitled", "microsoft word", "arxiv"))
    ):
        return meta[:240]
    cleaned = re.sub(r"([A-Za-z])-\n([A-Za-z])", r"\1\2", (first_page or "").replace("∗", "*"))
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    picked: list[str] = []
    title_preps = {
        "of",
        "in",
        "on",
        "for",
        "with",
        "to",
        "via",
        "towards",
        "from",
        "beyond",
        "when",
        "how",
        "why",
        "under",
        "without",
    }
    affil_re = re.compile(
        r"\b(abstract|university|institute|deepmind|berkeley|google|technion|independent|laboratory|college|school)\b",
        re.IGNORECASE,
    )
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
        acronyms = {
            "LLM",
            "LLMS",
            "NLP",
            "GPU",
            "IOI",
            "DORA",
            "LORA",
            "QLORA",
            "SFT",
            "DPO",
            "RLHF",
            "EAP",
        }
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
    yr_str = yr.group(0) if yr else "nd"
    stop = {
        "towards",
        "best",
        "practices",
        "of",
        "in",
        "on",
        "for",
        "and",
        "the",
        "a",
        "an",
        "with",
        "have",
        "going",
        "beyond",
        "when",
    }
    kw = "study"
    for word in re.findall(r"[A-Za-z0-9]+", title or ""):
        if word.lower() not in stop and len(word) >= 3:
            kw = word.lower()
            break
    return f"{first_author}{yr_str}{kw}"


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


def identity(text):
    return re.sub(r"[\W_]+", "", normalize_inline(text).casefold())


def detect_venue_from_pages(pages, metadata=None):
    first = str(pages.get(1) or pages.get("1") or "")
    header = re.split(r"(?im)^\s*(?:references|bibliography|参考文献)\s*$", first)[0]
    if (
        "合成研究 · 仅供系统验收" in header[:300]
        or (metadata or {}).get("author") == "PaperRepro · Synthetic benchmark"
    ):
        return {
            "kind": "synthetic",
            "venue": "合成验收测试论文（非公开出版文献）",
            "venue_status": "仅用于验证工作台功能",
            "venue_verified": False,
            "arxiv_id": "",
        }
    # arXiv stamps live in the margin. Do not import citations from the last page.
    stamp = re.search(r"(?im)^\s*arxiv:\s*(\d{4}\.\d{4,5})(v\d+)?(?=\s*(?:\[|$))", header)
    aid = stamp[1] if stamp else ""
    base = {
        "arxiv_id": aid,
        "arxiv_version": stamp[2] or "" if stamp else "",
        "venue_verified": False,
        "kind": "misc",
    }
    if re.search(r"under review|submitted (?:to|for)|anonymous submission", header[:500], re.IGNORECASE):
        return {**base, "venue": "审稿稿", "venue_status": "首页未提供正式录用依据", "kind": "review"}
    for pattern, basis in VENUE_PATTERNS:
        match = pattern.search(header[:3500])
        if match:
            found = normalize_inline(match[1])
            if found.isdigit():
                found = "ICML " + found
            return {
                **base,
                "kind": "conference",
                "venue": found,
                "venue_status": basis,
                "venue_verified": True,
            }
    if aid:
        return {
            **base,
            "kind": "preprint",
            "venue": f"arXiv 预印本（arXiv:{aid}）",
            "venue_status": "仅核实预印本，未确认会议或期刊发表信息",
        }
    return {**base, "venue": "发表信息待核验", "venue_status": "未在首页找到明确的发表依据"}


def resolve_publication(first_page, title):
    """Only look up a DOI printed on the article itself. Require matching title and identifier."""
    head = re.split(r"(?im)^\s*(references|bibliography|参考文献)\s*$", first_page)[0][:5500]
    match = re.search(
        r"(?i)(?:\bdoi\s*:\s*|https?://(?:dx\.)?doi\.org/)(10\.\d{4,9}/[-._;()/:A-Z0-9]+)", head
    )
    if not match or not title:
        return {}
    doi = match[1].rstrip(".,;")
    try:
        response = httpx.get(
            "https://api.crossref.org/works/" + quote(doi, safe="/"), timeout=5, follow_redirects=False
        )
        response.raise_for_status()
        data = response.json()["message"]
        if doi.lower() != data["DOI"].lower() or identity(title) != identity(data["title"][0]):
            return {}
        kind = {"journal-article": "journal", "proceedings-article": "conference"}.get(data["type"])
        venue = normalize_inline(data["container-title"][0])
        year = str(data["published"]["date-parts"][0][0])
        if not kind or not venue or not re.fullmatch(r"(19|20)\d{2}", year):
            return {}
        names = [
            " ".join([a.get("given", ""), a.get("family", "")]).strip() or a.get("name", "")
            for a in data.get("author", [])
        ]
        extras = {"doi": doi}
        for source, key in (("volume", "volume"), ("issue", "number"), ("page", "pages")):
            if data.get(source):
                extras[key] = str(data[source])
        return {
            "title": title,
            "kind": kind,
            "venue": venue,
            "year": year,
            "url": "https://doi.org/" + doi,
            "authors": " and ".join(filter(None, names)),
            "extras": extras,
        }
    except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError, AttributeError):
        return {}


def tex(text):
    special = {"\\": r"\textbackslash{}", "^": r"\textasciicircum{}", "~": r"\textasciitilde{}"}
    return "".join(special.get(c, "\\" + c if c in "{}&%$#_" else c) for c in normalize_inline(text))


def build_citation_and_bibtex(
    *,
    title,
    authors="",
    year="",
    venue="",
    arxiv_id="",
    synthetic=False,
    kind="misc",
    bib_authors="",
    book="",
    url="",
    extras=None,
):
    if synthetic:
        kind, authors, year = "synthetic", "PaperRepro", ""
    key = make_bib_key(bib_authors or authors, year, title)
    fields = {}
    if authors:
        names = bib_authors or re.sub(r"\s*[,，、;；]\s*", " and ", authors)
        fields["author"] = tex(names)
    fields["title"] = protect_bibtex_title(tex(title))
    if year:
        fields["year"] = year
    entry = {"conference": "inproceedings", "journal": "article"}.get(kind, "misc")
    if kind == "conference":
        fields["booktitle"] = tex(book or venue)
    if kind == "journal":
        fields["journal"] = tex(venue)
    if synthetic:
        fields["howpublished"] = "PaperRepro Local Acceptance Benchmark PDF"
    if arxiv_id:
        fields.update(eprint=arxiv_id, archivePrefix="arXiv")
    for k, v in (extras or {}).items():
        if k in ("doi", "volume", "number", "pages", "publisher", "series"):
            fields[k] = tex(v)
    if url:
        fields["url"] = tex(url)
    bib = (
        "@"
        + entry
        + "{"
        + key
        + ",\n"
        + ",\n".join("  " + k + " = {" + v + "}" for k, v in fields.items())
        + "\n}"
    )
    lead = (authors + " " if authors else "") + ("(" + year + "). " if year else "")
    location = venue if kind in ("conference", "journal", "synthetic") else ""
    if fields.get("publisher") == "PMLR":
        location += ". PMLR"
    if arxiv_id and kind not in ("conference", "journal"):
        location = "arXiv:" + arxiv_id
    if fields.get("volume"):
        location += ", " + fields["volume"]
        if fields.get("number"):
            location += "(" + fields["number"] + ")"
    if fields.get("pages"):
        location += ", " + fields["pages"].replace("--", "–")
    citation = lead + title + ("" if title.endswith(("?", "？", "!", "。", ".")) else ".")
    if location:
        citation += " " + location + "."
    if url and url.startswith("https://doi.org/"):
        citation += " " + url
    return citation, bib


def enrich_job_metadata(
    job,
    *,
    raw_title="",
    arxiv_id="",
    pdf_path=None,
    digest="",
    source_filename="",
    pages=None,
    pdf_meta=None,
    uploaded_via_ui=False,
):
    """Bind metadata to the paper, independently of the run's title or a model-suggested ID."""
    metadata = pdf_meta or {}
    count = len(pages) if pages else job.get("pdf_pages", 0)
    exact = KNOWN_PAPERS_BY_DIGEST.get(digest)
    available = bool(pages or (pdf_path and pdf_path.is_file()))
    if (
        not pages
        and available
        and job.get("paper_schema") == 2
        and not exact
        and job.get("pdf_source") != "本地原件缺失"
    ):
        return job
    if not pages and available and (not count or not exact):
        try:
            # Use the same bounded, short-lived parser for older imports as for new submissions.
            child = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-X",
                    "utf8",
                    str(Path(__file__).with_name("reader.py")),
                    str(pdf_path),
                ],
                capture_output=True,
                encoding="utf8",
                timeout=35,
                check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            parsed = json.loads(child.stdout)
            if parsed.get("pages"):
                pages = parsed["pages"]
                count = len(pages)
                metadata = parsed
        except (OSError, subprocess.SubprocessError, ValueError):
            pages = {}
    first = str((pages or {}).get(1) or (pages or {}).get("1") or "")
    info = detect_venue_from_pages(pages or {}, metadata)
    kind = info["kind"]
    aid = exact or info["arxiv_id"]
    if not available and not aid and re.fullmatch(r"\d{4}\.\d{4,5}", arxiv_id or ""):
        aid = arxiv_id
    known = KNOWN_PAPERS_BY_ARXIV.get(aid)
    if (
        known
        and not exact
        and available
        and (not first or identity(known["title"]) not in identity(first[:1400]))
    ):
        known = None
        aid = ""
        info.update(venue="发表信息待核验", venue_status="预印本编号与题名不符", venue_verified=False)
        kind = "misc"
    if kind == "review" and not exact:
        known = None
    title = normalize_inline(job.get("title") or raw_title)
    extracted = extract_title_from_first_page(first, metadata.get("title", ""))
    if (
        not title
        or title.startswith("正在读取论文")
        or (first and identity(title) not in identity(first[:2200]))
    ):
        title = extracted or title or "未命名论文"
    version = info.get("arxiv_version", "")
    authors = normalize_inline(job.get("authors") or metadata.get("author", ""))
    if first and authors and authors != metadata.get("author", ""):
        listed = re.split(r",|，|;| and |、", authors)
        if not all(identity(a) in identity(first[:3500]) for a in listed if a.strip()):
            authors = normalize_inline(metadata.get("author", ""))
    if "@" in authors or authors.lower() in ("unknown", "anonymous", "none"):
        authors = ""
    year = ""
    options = {}
    url = ""
    if known:
        title = known["title"]
        if job.get("legacy") or (raw_title and not uploaded_via_ui):
            note = job.get("run_note") or extract_run_note(raw_title, title)
            if note:
                job["run_note"] = note
        if exact:
            version = known["version"]
        authors, year, url = known["authors_display"], known["year"], known["url"]
        kind = "conference" if known.get("book") else "preprint"
        info.update(
            venue=known["venue"],
            venue_verified=kind == "conference",
            venue_status="已核对会议论文记录"
            if kind == "conference"
            else "仅核实 arXiv 公开稿，未确认正式发表信息",
        )
        options = {
            "bib_authors": known["authors"],
            "book": known.get("book", ""),
            "extras": known.get("extras"),
        }
        if job.get("legacy") or not is_chinese_overview(job.get("problem", "")):
            job["problem"] = known["problem_zh"]
    elif kind == "synthetic":
        title = extracted or title
        authors = "PaperRepro"
        if not is_chinese_overview(job.get("problem", "")):
            job["problem"] = (
                "本文用一个可以穷举的二分类任务，检验信号强度和方向如何影响分类准确率，并比较重排干扰项前后的结果。"
            )
    else:
        record = job.get("publication") or {}
        if record and identity(record["title"]) == identity(title) and kind != "review":
            kind = record["kind"]
            url = record["url"]
            year = record["year"]
            authors = record.get("authors") or authors
            options = {"extras": record["extras"]}
            info.update(
                venue=record["venue"]
                + (" " + year if kind == "conference" and year not in record["venue"] else ""),
                venue_verified=True,
                venue_status="DBLP 题名与作者一致"
                if record.get("authority") == "DBLP"
                else "Crossref 的 DOI 与题名均匹配",
            )
        else:
            found = re.search(r"\b(19|20)\d{2}\b", info["venue"]) if info["venue_verified"] else None
            if found:
                year = found[0]
            elif aid:
                year = "20" + aid[:2]
            elif re.fullmatch(r"(19|20)\d{2}", str(job.get("year", ""))) and job["year"] in first[:900]:
                year = job["year"]
        if not is_chinese_overview(job.get("problem", "")):
            job.pop("problem", None)
    external = f"https://arxiv.org/abs/{aid}{version}" if aid else ""
    fname = normalize_inline(source_filename or job.get("source_filename", ""))
    if fname:
        job["source_filename"] = fname
    if not available:
        source = "本地原件缺失"
    elif kind == "synthetic":
        source = "本机上传 · 合成验收材料"
    elif uploaded_via_ui and not job.get("legacy") and not job.get("imported_from_archive"):
        source = "本机上传"
    else:
        source = "历史任务存档" if aid != "2402.09353" else "历史任务补录的 arXiv 公开稿"
        job["imported_from_archive"] = True
    if available and fname:
        source += " · " + fname
    citation, bib = build_citation_and_bibtex(
        title=title,
        authors=authors.replace(" and ", ", "),
        year=year,
        venue=info["venue"],
        arxiv_id=aid,
        synthetic=kind == "synthetic",
        kind=kind,
        url=url or external,
        **options,
    )
    job.update(
        title=title,
        authors=authors,
        year=year,
        venue=info["venue"],
        venue_status=info["venue_status"],
        venue_verified=info["venue_verified"],
        publication_kind=kind,
        publication_url=url,
        arxiv_id=aid,
        arxiv_version=version,
        external_url=external,
        pdf_source=source,
        citation=citation,
        bibtex=bib,
        citation_complete=bool(authors and year and kind in ("conference", "journal", "preprint")),
    )
    if count:
        job["pdf_pages"] = count
    if available and (pages or exact):
        job["paper_schema"] = 2
    return job


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def lookup_dblp(title, first_page):
    """Resolve a public preprint only when a single publication matches its title and authors."""
    query = " ".join(re.findall(r"\w+", title))
    if len(query) < 10:
        return {}
    try:
        result = httpx.get(
            "https://api.dblp.org/v1/search/publ/api",
            params={"q": query, "h": 100, "format": "json"},
            timeout=6,
            follow_redirects=False,
        )
        result.raise_for_status()
        hits = result.json()["result"]["hits"]
        records = hits.get("hit", [])
        if int(hits.get("@total", len(records))) > len(records):
            return {}
        candidates = {}
        heading = identity(re.split(r"(?im)^\s*(?:abstract|摘要)\s*$", first_page[:2200])[0])
        if identity(title) not in heading:
            return {}
        for hit in records:
            row = hit["info"]
            if identity(unescape(row["title"])) != identity(title):
                continue
            key = row.get("key", "")
            venue = unescape(row.get("venue", ""))
            year = str(row.get("year", ""))
            if not venue or not re.fullmatch(r"(?:19|20)\d{2}", year):
                continue
            if key.startswith("conf/") and row.get("type") == "Conference and Workshop Papers":
                kind = "conference"
            elif (
                key.startswith("journals/")
                and not key.startswith("journals/corr/")
                and row.get("type") == "Journal Articles"
            ):
                kind = "journal"
            else:
                continue
            names = row.get("authors", {}).get("author", [])
            if isinstance(names, dict):
                names = [names]
            authors = [unescape(re.sub(r" \d{4}$", "", a["text"])) for a in names]
            if not authors or not all(identity(name) and identity(name) in heading for name in authors):
                continue
            if not re.fullmatch(r"[a-zA-Z0-9_./-]+", key) or ".." in key:
                continue
            candidates[key] = {
                "title": title,
                "kind": kind,
                "venue": venue,
                "year": year,
                "authors": " and ".join(authors),
                "url": "https://dblp.org/rec/" + key,
                "extras": {
                    k: row[k] for k in ("volume", "number", "pages", "doi") if isinstance(row.get(k), str)
                },
                "authority": "DBLP",
            }
        return next(iter(candidates.values())) if len(candidates) == 1 else {}
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        return {}
