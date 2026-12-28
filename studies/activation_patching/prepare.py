"""Fetch the public assets for this reviewed recipe. Never execute downloaded setup code."""

import ast
import hashlib
import json
import os
import tempfile
from pathlib import Path

import requests


def manifest():
    data = json.loads(Path("manifest.json").read_text(encoding="utf8"))
    if (
        hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        != "075fc400977259d61fc5bc82f232c469dcb26219111e31ec1df530ec7d37cb42"
    ):
        raise ValueError("Unexpected asset manifest")
    return data


def digest(path, git_blob=False):
    h = hashlib.sha1(f"blob {path.stat().st_size}\0".encode()) if git_blob else hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(4194304):
            h.update(block)
    return h.hexdigest()


def fetch(path, url, expected):
    path = Path(path)
    if path.is_file() and digest(path, len(expected) == 40) == expected:
        return
    if path.exists():
        raise ValueError(f"Unexpected contents at {path}, refusing to overwrite")
    print(url, "->", path, flush=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        with requests.get(url, timeout=90, stream=True) as response:
            response.raise_for_status()
            for block in response.iter_content(1048576):
                stream.write(block)
    if digest(temp, len(expected) == 40) != expected:
        raise ValueError(f"Checksum mismatch: {url} -> {temp}")
    temp.replace(path)


def main():
    raw = "https://raw.githubusercontent.com/"
    fetch(
        "P1GL.json",
        "https://www.jsonkeeper.com/b/P1GL",
        "658de27f9c32200f72244643f4a266fd0a40604f1127fc632a96e8636ce64952",
    )
    fetch(
        "potential_nouns.txt",
        raw
        + "hannamw/gpt2-greater-than/0e6dc8c2da87f7d2befeb2a4dd432fae404ea35a/cache/potential_nouns.txt",
        "2bdc734b1f4cc84700a7d13ec9da6c9648df94c21eb474ca61d475169178cc13",
    )
    fetch(
        "prompts.py.txt",
        raw
        + "ArthurConmy/Automatic-Circuit-Discovery/bc99ace817974b5584b7ee203d596a8e2bbcd399/acdc/docstring/prompts.py",
        "c7cdac728dc4f7064f62f1ac64afd21195e12a5124c63aebacf61f646c441121",
    )
    lines = Path("prompts.py.txt").read_text(encoding="utf8").splitlines()
    words = [lines[17].split('"')[1].split(), ast.literal_eval(lines[18].split("=", 1)[1])]
    Path("words.json").write_text(json.dumps(words), encoding="utf8")
    cache = Path(os.getenv("AP_CACHE", "../original-ioi/.paper-repro-assets"))
    ioi = "redwoodresearch/Easy-Transformer/ea15315dd24481e9e2ac5c3ef335d82907a1dc34/easy_transformer/ioi_dataset.py"
    fetch(
        cache / "source" / ioi,
        raw + ioi,
        "94a72de90e426382322fd690669024a0d2d4bd72a45ed9ce820a99ae9173d231",
    )
    hf = "https://huggingface.co/"
    rev = "607a30d783dfa663caf39e06633721c8d4cfcd7e"
    for name, sha in {
        "model.safetensors": "248dfc3911869ec493c76e65bf2fcf7f615828b0254c12b473182f0f81d3a707",
        "tokenizer.json": "8414cab924d8b9b33013f0d221c5862f365ee9be39c5c2bfae8a5a9e970478a6",
        "tokenizer_config.json": "5e04eb606e3a1583530a42e36c2a6b6615c86f34fe77e44d9ddeb43ff940931f",
        "config.json": "0daed7749b4f02b8f76240d5444551d7b08712dab4d0adb8239c56ba823bb7b4",
    }.items():
        fetch(
            cache / "model/openai-community/gpt2" / rev / name,
            hf + "openai-community/gpt2/resolve/" + rev + "/" + name,
            sha,
        )
    for key, m in manifest().items():
        for name, s in m["files"].items():
            dest = Path("fast-" + key if key in ("xl", "large", "j") else key) / name
            fetch(
                dest,
                hf + m["repo"] + "/resolve/" + m["revision"] + "/" + name,
                s.get("lfs", {}).get("sha256", s["blobId"]),
            )


if __name__ == "__main__":
    main()
