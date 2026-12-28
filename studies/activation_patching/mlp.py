"""PairedFacts and two-shot arithmetic. Evaluate grouped interventions in layer order."""

import hashlib
import json
import operator
import os
import random
import sys
import time
from pathlib import Path

import torch
from heads import checked, save, seed_all
from tokenizers import Tokenizer
from transformers import GPT2LMHeadModel, GPTJConfig, GPTJForCausalLM

D = "cuda"
SUFFIX = {
    "athletes": " professionally plays the sport of",
    "continents": " belongs to the continent of",
    "developers": " is developed by",
    "city_landmarks": " is in the city of",
}


def verify(folder, key):
    from prepare import manifest

    m = manifest()[key]
    for name, s in m["files"].items():
        p = folder / name
        h = hashlib.sha256() if "lfs" in s else hashlib.sha1(f"blob {s['size']}\0".encode())
        with p.open("rb") as f:
            while b := f.read(4194304):
                h.update(b)
        if h.hexdigest() != (s["lfs"]["sha256"] if "lfs" in s else s["blobId"]):
            raise ValueError(str(p))
    return m["revision"]


def facts(enc, bos):
    pairs = json.loads(
        checked("P1GL.json", "658de27f9c32200f72244643f4a266fd0a40604f1127fc632a96e8636ce64952")
    )
    assert len(pairs) == 145
    for d in pairs:
        for k in (0, 1):
            a, b = [enc(d["answer"][i]) for i in (k, 1 - k)]
            x, z = [bos + enc(d["pair"][i]) for i in (k, 1 - k)]
            suffix = enc(SUFFIX[d["category"]])
            assert len(x) == len(z) == d["length"] - 1 + len(bos)
            assert len(a) == len(b) == 1 and a != b and x[-len(suffix) :] == z[-len(suffix) :] == suffix
            yield x, z, a[0], b[0], list(range(len(bos), len(x) - len(suffix)))


def arithmetic(enc, bos, op, tight=False):
    fn = {"+": operator.add, "-": operator.sub, "*": operator.mul}[op]

    def draw():
        return [random.randint(1, 23 if op == "*" else 250) for _ in range(2)]

    gap = "" if tight else " "

    def answer(a, b):
        return enc(gap + str(fn(a, b)))[0]

    def line(a, b):
        return gap.join((str(a), op, str(b), "="))

    for _ in range(200):
        prefix = "".join(f"{line(a, b)}{gap}{fn(a, b)}\n" for a, b in [draw(), draw()])
        start = len(bos + enc(prefix))
        a, b = draw()
        if len(bos + enc(prefix + line(a, b))) != start + 4:
            raise ValueError("unexpected tokenization")
        for _attempt in range(5000):
            c, d = draw()
            x, z = [bos + enc(prefix + line(u, v)) for u, v in ((a, b), (c, d))]
            if len(x) == len(z) == start + 4 and answer(a, b) != answer(c, d):
                break
        else:
            raise ValueError("cannot construct STR pair")
        yield x, z, answer(a, b), answer(c, d), [start, start + 2]


class Model:
    def __init__(self, key, folder):
        self.key = key
        self.revision = verify(folder, key)
        self.t = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self.j = key == "j"
        if self.j:
            config = GPTJConfig.from_pretrained(folder, local_files_only=True)
            config._attn_implementation = "eager"
            from accelerate import init_empty_weights

            with init_empty_weights():
                m = GPTJForCausalLM(config)
            path = folder / "pytorch_model.bin"
            with path.open("rb") as f:
                mmap = f.read(2) == b"PK"
            weights = torch.load(path, map_location="cpu", weights_only=True, mmap=mmap)
            missing, extra = m.load_state_dict(weights, strict=False, assign=True)
            assert not missing and all(k.endswith((".attn.bias", ".attn.masked_bias")) for k in extra), (
                missing,
                extra,
            )
            del weights
        else:
            m = GPT2LMHeadModel.from_pretrained(
                folder,
                torch_dtype=torch.float16,
                local_files_only=True,
                attn_implementation="sdpa",
                use_safetensors=True,
            )
        self.m = m.eval().half()
        self.tr = m.transformer
        self.blocks = self.tr.h
        self.n = len(self.blocks)
        self.tr.ln_f.to(D)
        m.lm_head.to(D)
        self.fixed = 0
        for l in self.blocks:
            if torch.cuda.mem_get_info()[0] < (4600 if self.j else 2900) * 2**20:
                break
            l.to(D)
            self.fixed += 1
        print("GPU resident", self.fixed, self.n)

    def step(self, l, x, patch=None):
        block = self.blocks[l]
        y = block.ln_1(x)
        kw = {}
        if self.j:
            kw["position_ids"] = torch.arange(x.size(1), device=D)[None, :]
            # GPT-J eager attention expects the caller to build the causal mask.
            kw["attention_mask"] = torch.full((1, 1, x.size(1), x.size(1)), float("-inf"), device=D).triu(
                1
            )
            attn = block.attn(y, use_cache=False, **kw)[0]
            mlp = block.mlp(y)
            if patch:
                mask, pos, ref = patch
                mlp[mask, pos] = ref
            return attn + mlp + x, mlp
        res = x + block.attn(y, use_cache=False, **kw)[0]
        mlp = block.mlp(block.ln_2(res))
        if patch:
            mask, pos, ref = patch
            mlp[mask, pos] = ref
        return res + mlp, mlp

    def logits(self, y, end):
        return self.m.lm_head(self.tr.ln_f(y[torch.arange(len(y), device=D), end])).float()

    def measure(self, y, end, a, b):
        v = self.logits(y, end)
        labels = torch.stack([a, b], 1)
        p = v.softmax(-1).gather(1, labels)
        return torch.stack(
            (p[:, 0], -v.gather(1, labels).diff(dim=1).flatten(), p[:, 1], (v.argmax(-1) == a).float()), 1
        )

    def run(self, task, seed, bos):
        seed_all(seed)

        def enc(s):
            return self.t.encode(s, add_special_tokens=False).ids

        start = [50256] if bos else []
        op = {"add": "+", "sub": "-", "mul": "*"}.get(task.removeprefix("tight-"))
        rows = list(arithmetic(enc, start, op, task.startswith("tight-")) if op else facts(enc, start))
        inputs, z, a, b, pos = zip(*rows)
        end = torch.tensor([len(x) - 1 for x in inputs], device=D)
        a, b = torch.tensor(a, device=D), torch.tensor(b, device=D)
        n = len(a)
        pad = lambda seq: torch.nn.utils.rnn.pad_sequence(
            [torch.tensor(x) for x in seq], batch_first=True
        )
        x = self.tr.wte(pad(inputs).to(self.tr.wte.weight.device)).to(D)
        t = x.size(1)
        p = torch.arange(t, device=D)
        where = torch.zeros(n, t, dtype=torch.bool, device=D)
        for i, v in enumerate(pos):
            where[i, v] = True
        sigma = x[p <= end[:, None]].float().std() * 3
        gn = x + torch.randn_like(x) * where[:, :, None] * sigma
        h = torch.cat((x, self.tr.wte(pad(z).to(self.tr.wte.weight.device)).to(D), gn))
        if not self.j:
            h += self.tr.wpe(p.cpu()).to(D)
        print(task, h.shape, h.dtype, sigma.item())
        # MLP values and post-block states are reused for all interventions.
        cache = []
        for l, block in enumerate(self.blocks):
            block.to(D)
            results = [self.step(l, g) for g in h.split(120)]
            h = torch.cat([v[0] for v in results])
            mlp = torch.cat([v[1] for v in results])
            cache.append((h[n:].cpu(), mlp.cpu()))
            if l >= self.fixed:
                block.cpu()
        baseline = torch.cat([self.measure(v, end, a, b) for v in h.chunk(3)]).view(3, n, 4)
        print("baseline", baseline.mean(1).tolist())
        keep = baseline[0, :, 3].bool() if op else torch.ones_like(a, dtype=torch.bool)
        assert int(keep.sum()) > 0
        ix = torch.where(keep)[0]
        meta = dict(
            task=task,
            seed=seed,
            model=self.key,
            revision=self.revision,
            bos=bos,
            sigma=sigma.item(),
            clean=baseline[0, keep].tolist(),
            str_base=baseline[1, keep].tolist(),
            gn_base=baseline[2, keep].tolist(),
            examples=[rows[i] for i in ix.tolist()],
        )
        name = f"{self.key}-{task}-{seed}-bos{int(bos)}"
        prior = Path(name + "-base.json")
        can_resume = prior.exists() and json.loads(prior.read_text()) == json.loads(json.dumps(meta))
        save(name + "-base", **meta)
        if not bos:
            return
        widths = [1] if op else {"xl": [5, 1, 3, 10], "large": [5, 3], "j": [5]}[self.key]
        for w in widths:
            if can_resume and Path(f"{name}-w{w}.json").exists():
                continue
            last_only = op or w == 1 or self.key == "large"
            indices = (
                [(i, end[i].item() if op else pos[i][-1]) for i in ix.tolist()]
                if last_only
                else [(i, k) for i in ix.tolist() for k in range(1, len(inputs[i]))]
            )
            i, k = torch.tensor(indices, device=D).T
            cor = torch.cat([i, i + n])
            k = k.repeat(2)
            sample = i.repeat(2)
            out = []
            # Limit active intervention states to ~850 MiB. Stream GPT-J layers when needed.
            group = max(1, min(self.n, int(850 * 2**20 / (len(k) * t * x.size(2) * 2))))
            for lo in range(0, self.n, group):
                centers = list(range(lo, min(lo + group, self.n)))
                active = {}
                for l in range(max(0, lo - w // 2), self.n):
                    block = self.blocks[l]
                    if active:
                        block.to(D)
                        use = [idx for idx in active if idx + (w - 1) // 2 >= l]
                        ref = cache[l][1][:n].to(D)[sample, k] if use else None
                        for c, state in active.items():
                            for off in range(0, len(k), 160):
                                sl = slice(off, off + 160)
                                patch = (
                                    (torch.arange(len(k[sl]), device=D), k[sl], ref[sl])
                                    if c in use
                                    else None
                                )
                                state[sl] = self.step(l, state[sl], patch)[0]
                        if l >= self.fixed:
                            block.cpu()
                    for c in centers:
                        if l == max(0, c - w // 2):
                            post, m = cache[l]
                            state = post.to(D)[cor]
                            vals = m.to(D)
                            state[torch.arange(len(k), device=D), k] += vals[sample, k] - vals[n + cor, k]
                            active[c] = state
                for v in active.values():
                    scores = [
                        self.measure(v[s], end[sample[s]], a[sample[s]], b[sample[s]])[:, :3]
                        for s in (slice(u, u + 160) for u in range(0, len(v), 160))
                    ]
                    out.append(torch.cat(scores).view(2, len(i), 3).cpu())
                print(task, w, centers[-1], time.strftime("%H:%M:%S"))
                del active, state, v
            save(f"{name}-w{w}", width=w, positions=indices, patched=torch.stack(out).tolist())


if __name__ == "__main__":
    seed_all(42)
    key, folder, *tasks = sys.argv[1:]
    m = Model(key, Path(folder))
    for task in tasks:
        m.run(task, int(os.environ.get("AP_SEED", "42")), True)
