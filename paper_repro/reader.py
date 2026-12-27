"""Parse in a short-lived process, before handing bounded evidence to Codex."""

import json
import sys


def read(path):
    from pypdf import PdfReader

    pdf = PdfReader(path)
    if pdf.is_encrypted or not 1 <= len(pdf.pages) <= 400:
        raise ValueError("PDF 加密或页数超限")
    pages = {}
    total = 0
    for i, p in enumerate(pdf.pages, 1):
        text = p.extract_text().strip()
        total += len(text)
        if total > 900000 or len(text) > 80000:
            raise ValueError("文档文字量过大，请拆分后导入")
        pages[str(i)] = text
    if total < 100:
        raise ValueError("文字不足，需要先进行 OCR")
    meta_title = str((pdf.metadata and pdf.metadata.title) or "")[:240]
    meta_author = str((pdf.metadata and pdf.metadata.author) or "")[:240]
    return {"title": meta_title, "author": meta_author, "pages": pages}


if __name__ == "__main__":
    try:
        print(json.dumps(read(sys.argv[1])))
    except Exception as exc:  # noqa: BLE001 - redact parser internals at the subprocess boundary
        print(
            json.dumps(
                {"error": str(exc)[:120] if isinstance(exc, ValueError) else "PDF 文件损坏或无法提取文字"}
            )
        )
