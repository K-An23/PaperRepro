"""Offline, pinned IOI and Greater Than study. Run inside the verified asset directory."""

import hashlib
import json
import os
import random
import re
import sys
import types
from pathlib import Path

import numpy as np
import torch
from transformers import AutoTokenizer, GPT2LMHeadModel

BASE = Path(os.environ.get("AP_CACHE", "../original-ioi/.paper-repro-assets"))
SMALL = BASE / "model/openai-community/gpt2/607a30d783dfa663caf39e06633721c8d4cfcd7e"
IOI = (
    BASE
    / "source/redwoodresearch/Easy-Transformer/ea15315dd24481e9e2ac5c3ef335d82907a1dc34/easy_transformer/ioi_dataset.py"
)
D = "cuda"


def checked(p, sha):
    b = Path(p).read_bytes()
    if hashlib.sha256(b).hexdigest() != sha:
        raise ValueError(str(p))
    return b


def seed_all(seed):
    torch.set_grad_enabled(False)
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.backends.cuda.matmul.allow_tf32 = True


def save(name, **data):
    dest = Path(name + ".json")
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, allow_nan=False), encoding="utf8")
    tmp.replace(dest)
    print(dest, flush=True)


def inputs(t, task):
    if task == "years":
        nouns = (
            checked(
                "potential_nouns.txt", "2bdc734b1f4cc84700a7d13ec9da6c9648df94c21eb474ca61d475169178cc13"
            )
            .decode()
            .split()
        )
        years = [
            y
            for y in range(1102, 1800)
            if 2 <= y % 100 <= 98 and t.encode(f" {y}") == t.encode(f" {y // 100}") + t.encode(str(y)[2:])
        ]
        chosen = random.choices(years, k=300)
        x = torch.tensor(
            [
                t.encode(f"The {random.choice(nouns)} lasted from the year {y} to the year {y // 100}")
                for y in chosen
            ]
        )
        ids = torch.tensor([t.encode(f"{i:02d}")[0] for i in range(100)])
        yy = torch.tensor(chosen) % 100
        assert torch.equal(x[:, -5], ids[yy])
        z = x.clone()
        z[:, -5] = ids[1]
        return x, z, dict(end=torch.full_like(yy, x.size(1) - 1), yy=yy), ids
    src = (
        checked(IOI, "94a72de90e426382322fd690669024a0d2d4bd72a45ed9ce820a99ae9173d231")
        .decode("utf-8-sig")
        .replace("\r\n", "\n")
    )
    gen = types.ModuleType("ioi_dataset")
    for line in (
        "from site import PREFIXES",
        "import pandas as pd",
        "import matplotlib.pyplot as plt",
        "from tqdm import tqdm",
    ):
        src = re.sub("^" + re.escape(line) + "[ \t]*$", "", src, flags=re.MULTILINE)
    exec(compile(src, str(IOI), "exec"), gen.__dict__)
    ds = gen.IOIDataset(prompt_type="mixed", tokenizer=t, N=500, prepend_bos=False)
    x = ds.toks.long()
    ix = {k: ds.word_idx[k].long() for k in ["IO", "S", "S2", "end"]}
    ix.update(io=torch.tensor(ds.io_tokenIDs), s=torch.tensor(ds.s_tokenIDs))
    if task == "ioi":
        prompts = gen.gen_flipped_prompts(ds.ioi_prompts, None, flip=("S2", "IO"))
        z = t([p["text"] for p in prompts], padding=True, return_tensors="pt").input_ids
        assert (z != x).sum() == 500 and torch.equal(z[range(500), ix["S2"]], ix["io"])
    else:
        names = sorted({t.encode(" " + n)[0] for n in gen.NAMES if len(t.encode(" " + n)) == 1})
        z = x.clone()
        for i in range(len(x)):
            new = random.sample(sorted(set(names) - {int(ix["io"][i]), int(ix["s"][i])}), 3)
            for k, v in zip(["S", "IO", "S2"][: 3 if task == "abc" else 2], new):
                z[i, ix[k][i]] = v
    return x, z, ix, None


def effect(logits, ix, clean, ids=None):
    row = torch.arange(len(logits), device=D)
    p = logits.softmax(-1)
    if ids is None:
        pr = p[row, ix["io"]]
        ld = logits[row, ix["io"]] - logits[row, ix["s"]]
    else:
        delta = torch.arange(100, device=D) - ix["yy"][:, None]
        pr = (p[:, ids] * (delta > 0)).sum(-1)
        ld = (logits[:, ids] * delta.sign()).sum(-1)
    kl = (clean.softmax(-1) * (logits.log_softmax(-1) - clean.log_softmax(-1))).sum(-1)
    return torch.stack((pr, ld, kl), -1)


def run(task, seed):
    seed_all(seed)
    checked(
        SMALL / "model.safetensors", "248dfc3911869ec493c76e65bf2fcf7f615828b0254c12b473182f0f81d3a707"
    )
    t = AutoTokenizer.from_pretrained(SMALL, local_files_only=True)
    t.pad_token = t.eos_token
    x, z, ix, ids = inputs(t, task)
    m = (
        GPT2LMHeadModel.from_pretrained(
            SMALL, local_files_only=True, attn_implementation="eager", use_safetensors=True
        )
        .eval()
        .to(D)
    )
    tr = m.transformer
    x, z = x.to(D), z.to(D)
    if ids is not None:
        ids = ids.to(D)
    clean = tr.wte(x)
    valid = torch.arange(x.size(1), device=D) <= ix["end"].to(D)[:, None]
    sigma = 3 * clean[valid].std()
    gn = clean + (z != x).unsqueeze(-1) * torch.randn_like(clean) * sigma
    for tag, embed in [("STR", tr.wte(z)), ("GN", gn)][: 1 if task == "abc" else 2]:
        parts = []
        for start in range(0, len(x), 50):
            sl = slice(start, start + 50)
            batch = {k: v[sl].to(D) for k, v in ix.items()}
            row = torch.arange(len(x[sl]), device=D)
            end = batch["end"]
            acts = {}
            si = {7: [3, 9], 8: [6, 10]}

            def observe(layer):
                def hook(mod, args, out):
                    acts[layer] = out.clone()

                return hook

            def restore(layer):
                def hook(mod, args, out):
                    for h in si[layer]:
                        i = 1536 + 64 * h
                        out[..., i : i + 64] = acts[layer][..., i : i + 64]

                return hook

            def forward(e, layers=None, fn=None):
                hooks = (
                    [getattr(tr.h[l].attn, layers).register_forward_hook(fn(l)) for l in si] if fn else []
                )
                out = tr(
                    inputs_embeds=e, use_cache=False, output_hidden_states=True, output_attentions=True
                )
                for hook in hooks:
                    hook.remove()
                return out, m.lm_head(out.last_hidden_state[row, end]).float()

            def attention(out):
                if task != "ioi":
                    return {}
                nm = sum(out.attentions[l][row, h, end] for l, h in [(9, 6), (9, 9), (10, 0)]) / 3
                return {"nm_" + k: nm[row, batch[k]] for k in ["IO", "S", "S2"]} | {
                    "dup": out.attentions[0][row, 10, batch["S2"], batch["S"]]
                }

            a, cl = forward(clean[sl], "c_attn", observe)
            b, co = forward(embed[sl])
            base = effect(co, batch, cl, ids)
            stats = {"clean": effect(cl, batch, cl, ids), "corrupt": base}
            if task == "ioi":
                c, pt = forward(embed[sl], "c_attn", restore)
                stats["si"] = effect(pt, batch, cl, ids)
                for label, out in zip(["clean", "corrupt", "si"], [a, b, c]):
                    stats.update({label + "_" + k: v for k, v in attention(out).items()})
            matrix = []
            for l, block in enumerate(tr.h):
                # Only the changed head's projected contribution differs at this layer.
                def heads(out):
                    v = block.attn.c_attn(block.ln_1(out.hidden_states[l]))[..., 1536:]
                    v = v.reshape(len(row), -1, 12, 64).transpose(1, 2)
                    return out.attentions[l] @ v

                diff = heads(a) - heads(b)
                weight = block.attn.c_proj.weight.reshape(12, 64, 768)
                offset = torch.einsum("bhtd,hde->hbte", diff, weight)
                old = b.hidden_states[l]
                res = old + block.attn(block.ln_1(old), use_cache=False)[0]
                for lo in range(0, 12, 3):
                    y = (res + offset[lo : lo + 3]).flatten(0, 1)
                    y = y + block.mlp(block.ln_2(y))
                    for tail in tr.h[l + 1 :]:
                        y = tail(y, use_cache=False)[0]
                    logits = m.lm_head(tr.ln_f(y[torch.arange(len(y), device=D), end.repeat(3)])).float()
                    for v in logits.chunk(3):
                        matrix.append(effect(v, batch, cl, ids) - base)
            stats["effects"] = torch.stack(matrix, 1)
            parts.append({k: v.cpu() for k, v in stats.items()})
            print(task, tag, start, stats["clean"].mean(0).tolist(), base.mean(0).tolist())
        full = {k: torch.cat([p[k] for p in parts]) for k in parts[0]}
        save(
            f"{task}-{seed}-{tag}",
            task=task,
            seed=seed,
            tag=tag,
            n=len(x),
            sigma=sigma.item(),
            token_hash=hashlib.sha256(torch.stack([x, z]).cpu().numpy().tobytes()).hexdigest(),
            **{k: v.tolist() for k, v in full.items()},
        )


if __name__ == "__main__":
    for task in sys.argv[2:]:
        run(task, int(sys.argv[1]))
