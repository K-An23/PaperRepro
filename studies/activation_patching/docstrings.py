"""Appendix D. Docstring prompts use the ACDC word lists and reST template."""

import json
import random
from pathlib import Path

import torch
import torch.nn.functional as F
from heads import D, checked, effect, save, seed_all
from mlp import verify
from tokenizers import Tokenizer


def prompts():
    variables, nouns = json.loads(
        checked("words.json", "60b555240fde16b8b1826648e54b233b595535cb82c00c96819940490cb7ae79")
    )
    t = Tokenizer.from_file("digits/tokenizer.json")
    for i in range(200):
        r = random.Random(i)
        names = r.sample(variables, 15)
        f, bad = names[:2]
        a, b, c, u, v, d = names[9:]

        def words(n):
            return " ".join(r.sample(nouns, n))

        text = (
            f"\ndef {f}(self, {u}, {v}, {a}, {b}, {c}, {d}):\n"
            f'    """{words(3)}\n\n    :param {a}: {words(2)}\n    :param {b}: {words(2)}\n    :param'
        )
        x = [t.token_to_id("<|BOS|>")] + t.encode(text).ids
        good, wrong = [t.encode(" " + s).ids for s in [c, bad]]
        assert len(good) == len(wrong) == 1
        yield x, good[0], wrong[0], x.index(good[0])


def run(seed):
    seed_all(seed)
    for key in ("attn", "digits"):
        verify(Path(key), key)
    w = torch.load("attn/model_final.pth", map_location="cpu", weights_only=True)
    w = {k: v.to(D) for k, v in w.items()}
    x, a, b, pos = map(lambda x: torch.tensor(x, device=D), zip(*prompts()))
    assert pos.unique().numel() == 1
    pos = int(pos[0])
    t = x.size(1)
    row = torch.arange(len(x), device=D)
    ix = {"io": a, "s": b}
    z = x.clone()
    z[:, pos] = b
    base = w["embed.W_E"][x]
    sigma = 3 * base.std()
    noise = base.clone()
    noise[:, pos] += torch.randn_like(noise[:, pos]) * sigma

    def ln(k, y):
        return F.layer_norm(y, (512,), w[k + ".w"], w[k + ".b"])

    def layer(l, y):
        s = f"blocks.{l}."
        norm = ln(s + "ln1", y)
        k = s + "attn."
        q, key, v = [
            torch.einsum("btd,hdm->bhtm", norm, w[k + "W_" + j]) + w[k + "b_" + j][:, None, :]
            for j in "QKV"
        ]
        heads = F.scaled_dot_product_attention(q, key, v, is_causal=True)
        out = y + torch.einsum("bhtm,hmd->btd", heads, w[k + "W_O"]) + w[k + "b_O"]
        return out, heads

    def logits(y):
        return ln("ln_final", y[:, -1]) @ w["unembed.W_U"]

    def forward(y):
        history = []
        y = y + w["pos_embed.W_pos"][:t]
        for l in range(4):
            y, h = layer(l, y)
            history.append((y, h))
        return logits(y), history

    cl, ref = forward(base)
    print("accuracy", (cl.argmax(1) == a).float().mean().item(), "pos", pos, "tokens", t)
    for tag, e in [("STR", w["embed.W_E"][z]), ("GN", noise)]:
        co, hist = forward(e)
        score = effect(co, ix, cl)
        result = []
        for l, (y, heads) in enumerate(hist):
            delta = ref[l][1] - heads
            for h in range(8):
                offsets = delta[:, h] @ w[f"blocks.{l}.attn.W_O"][h]
                for p in range(t):
                    state = y.clone()
                    state[:, p] += offsets[:, p]
                    for tail in range(l + 1, 4):
                        state = layer(tail, state)[0]
                    result.append((effect(logits(state), ix, cl) - score).cpu())
            print(l, tag)
        save(
            f"doc-{seed}-{tag}",
            task="doc",
            tag=tag,
            n=len(x),
            seed=seed,
            pos=pos,
            t=t,
            sigma=sigma.item(),
            accuracy=(cl.argmax(1) == a).float().mean().item(),
            clean=effect(cl, ix, cl).tolist(),
            corrupt=score.tolist(),
            effects=torch.stack(result, 1).tolist(),
        )


if __name__ == "__main__":
    run(42)
