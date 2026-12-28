"""Separate sensitivity analysis. Score complete answers by greedy teacher-forced exact match."""

import operator
import random
from pathlib import Path

import torch
from heads import D, save, seed_all
from mlp import Model


def run():
    seed_all(42)
    m = Model("j", Path("fast-j"))
    rows = []
    for name, op, fn in [
        ("add", "+", operator.add),
        ("sub", "-", operator.sub),
        ("mul", "*", operator.mul),
    ]:
        r = random.Random(42)

        def draw():
            return r.randint(1, 23 if name == "mul" else 250)

        for i in range(200):
            pairs = [(draw(), draw()) for _ in range(3)]
            for expr, ans in [(" ", " "), ("", ""), ("", " "), (" ", "")]:
                lines = [f"{x}{expr}{op}{expr}{y}{expr}={ans}{fn(x, y)}" for x, y in pairs]
                answer = ans + str(fn(*pairs[-1]))
                prompt = "\n".join(lines)[: -len(answer)]
                enc = lambda s: m.t.encode(s, add_special_tokens=False).ids
                x = [50256] + enc(prompt)
                a = enc(answer)
                rows.append(
                    dict(
                        name=name,
                        i=i,
                        spaces=[len(expr), len(ans)],
                        tokens=x + a[:-1],
                        a=a,
                        answer=answer,
                    )
                )
    for off in range(0, len(rows), 400):
        chunk = rows[off : off + 400]
        x = torch.nn.utils.rnn.pad_sequence([torch.tensor(d["tokens"]) for d in chunk], batch_first=True)
        y = m.tr.wte(x).to(D)
        for l, block in enumerate(m.blocks):
            block.to(D)
            y = torch.cat([m.step(l, v)[0] for v in y.split(80)])
            if l >= m.fixed:
                block.cpu()
        preds = torch.cat([m.m.lm_head(m.tr.ln_f(v)).argmax(-1).cpu() for v in y.split(32)])
        for j, d in enumerate(chunk):
            end = len(d["tokens"])
            d["pred"] = preds[j, end - len(d["a"]) : end].tolist()
        print(off)
    save("format-diagnostic", rows=rows)


if __name__ == "__main__":
    run()
