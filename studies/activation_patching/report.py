"""Recompute metrics from raw records. No targets or UI values enter inference."""

import hashlib
import json
from pathlib import Path

import numpy as np

PDF = "8ba9f928e321ad2f319bf0ac62ae582d8a70befbe88d0f85773302d64252d396"
INVENTORY = "508adb6862f981c80279fc0091c54ab3ac57210a58b1ac0b232a71a151003793"
TAGS = ("STR", "GN")
METRICS = ("概率", "归一化 Logit 差", "KL 散度")
# Tables 5, 4 and 3. Sign encodes direction, not significance.
SETS = {
    "ioi": [
        ("5.5 7.9 8.6 8.10 9.9 -10.7", "3.0 5.5 7.9 8.6 -0.10 -10.7 -11.10"),
        ("5.5 7.9 8.6 8.10 9.9 -10.7 -11.10", "3.0 5.5 7.9 8.6 8.10 9.9 -10.7 -11.10"),
        ("5.5 7.9 8.6 8.10 9.9 -10.7 -11.10", "5.5 7.9 8.6 -0.10 -10.7 -11.10"),
    ],
    "pair": [("9.9", "9.6 9.9 10.0")] + [("9.6 9.9 10.0 -10.7 -11.10",) * 2] * 2,
    "years": [
        ("7.10 8.11 9.1", "5.5 6.1 6.9 7.10 7.11 8.8 9.1"),
        ("6.9 7.10 8.11 9.1 10.4", "0.9 7.10 8.10 9.1 10.4 -6.1 -8.6 -9.5"),
        ("6.9 7.10 8.11 9.1 -10.7", "5.5 6.1 6.9 7.10 7.11 8.8 9.1 -5.9 -7.6"),
    ],
}
DOC = [
    (("", "3.0 3.6"), ("", "3.0 3.6")),
    (("0.0 0.1 0.5", "2.3 3.0 3.5 3.6"), ("0.5", "1.4 1.5 2.2 2.3 3.0 3.6 3.7")),
    (("0.0 0.1 0.5 2.2", "2.3 3.0 3.6"), ("", "2.2 2.3 3.0 3.5 3.6")),
]


def finite(x, shape):
    arr = np.asarray(x, dtype=float)
    if arr.shape != shape or not np.isfinite(arr).all():
        raise ValueError(f"测量不完整 {arr.shape} ≠ {shape}")
    return arr


def headsets(v, doc=None):
    z = (v - v.mean()) / v.std()
    if doc is not None:
        return [
            {f"{i // 8}.{i % 8}" for i in np.where(z.reshape(32, -1)[:, p] > 2)[0]} for p in (doc, -1)
        ]
    return [{("-" if z[i] < 0 else "") + f"{i // 12}.{i % 12}" for i in np.where(abs(z) > 2)[0]}]


def curve(label, values):
    return dict(label=label, values=np.round(values, 7).tolist())


def compact(s):
    return "、".join(sorted(s, key=lambda h: tuple(map(int, h.lstrip("-").split("."))))) or "无"


class Review:
    def __init__(self, root, job):
        self.root = Path(root)
        self.job = job
        self.items = job["items"]
        if hashlib.sha256("\n".join(x["title"] for x in self.items).encode()).hexdigest() != INVENTORY:
            raise ValueError("本实验清单与待复核报告不匹配")
        for x in self.items:
            for k in (
                "elapsed",
                "result",
                "command",
                "script",
                "series",
                "maps",
                "verification",
                "blocked",
            ):
                x.pop(k, None)
            x.update(status="待执行", trials=[], conclusion="等待回收并校验测量记录。")
        self.files = {}
        self.data = {}

    def read(self, name):
        raw = (self.root / (name + ".json")).read_bytes()
        self.files[name] = hashlib.sha256(raw).hexdigest()
        return json.loads(raw)

    def record(self, i, result, ok, reason, cmd, setup, detail="", series=None, maps=None):
        x = self.items[i]
        x.update(
            result=result,
            status="达标" if ok else "未达标",
            conclusion=reason,
            verification=detail,
            script=str(self.root / cmd.split()[0]),
            command="python " + cmd,
            parameters=setup,
            series=series or [],
            maps=maps or [],
            trials=[],
        )
        if ok is None:
            x["status"] = "无法进行"
        if i in (1, 2, 7, 13):
            criterion = "按容差比较"
        elif i in (8, 9, 10, 27, 28, 29, 30, 31, 32, 33, 34, 35):
            criterion = "逐头比对"
        elif i == 36:
            criterion = "补充诊断"
        elif i in (3, 4, 5, 6, 17, 25):
            criterion = "峰值或比值核对"
        else:
            criterion = "现象或方向核对"
        x["basis"] = criterion if i else "示意图"
        x["status"] = str(x["status"])

    def heads(self):
        for task, start, n in [
            ("ioi", 8, 500),
            ("abc", 15, 500),
            ("pair", 33, 500),
            ("years", 30, 300),
            ("doc", 27, 200),
        ]:
            doc = task == "doc"
            tags = TAGS[:1] if task == "abc" else TAGS
            seeds = [42] if doc else [42, 43]
            cmd = "docstrings.py" if doc else "heads.py 42 " + task
            setup = (
                "attn-only-4l，ACDC reST 模板与词表，样本种子 0–199，噪声种子 42。逐位置修补 32 个头。"
                if doc
                else f"GPT-2 small，{n} 条，主运行种子 42，另用 43 独立复测，均未加起始符。按全序列修补 144 个头。"
            )
            setup += " 按全部干预的均值 ±2 个总体标准差筛选。"
            if task == "years":
                setup += " 采用 Hanna 词表，年份按两段分词筛选，STR 将后两位改为 01。"
            for seed in seeds:
                for tag in tags:
                    d = self.read(f"{task}-{seed}-{tag}")
                    if (d["task"], d["seed"], d["tag"], d["n"]) != (task, seed, tag, n):
                        raise ValueError(task)
                    e = finite(d.pop("effects"), (n, 32 * d["t"] if doc else 144, 3)).mean(0)
                    for k in ("clean", "corrupt"):
                        d[k] = finite(d[k], (n, 3))
                    e[:, 1] /= (d["clean"][:, 1] - d["corrupt"][:, 1]).mean()
                    d["e"] = e
                    self.data[task, seed, tag] = d
            if task == "abc":
                continue
            for m in range(3):
                notes = []
                maps = []
                exact = True
                scores = []
                for seed in seeds:
                    for t, tag in enumerate(tags):
                        d = self.data[task, seed, tag]
                        v = d["e"][:, m]
                        found = headsets(v, d["pos"] if doc else None)
                        ref = DOC[m][t] if doc else [SETS[task][m][t]]
                        labels = ["定义位置", "末位置"] if doc else [""]
                        for label, got, target in zip(labels, found, ref):
                            goal = set(target.split())
                            title = f"{tag} {label} · 种子 {seed}"
                            notes.append(
                                f"{title}　检出 {compact(got)}。遗漏 {compact(goal - got)}，额外 {compact(got - goal)}。"
                            )
                            if seed == 42:
                                exact = exact and got == goal
                                scores.append(
                                    f"{tag}{label} 命中 {len(got & goal)}/{len(goal)}，额外 {len(got - goal)}"
                                    if goal
                                    else f"{tag}{label} 额外 {len(got)}"
                                )
                        if seed == 42:
                            maps.append(curve(tag, v.reshape(32, -1) if doc else v.reshape(12, 12)))
                note = (
                    "与原表所列位置的检测结果一致。"
                    if exact
                    else "未能逐头重现原表。额外或遗漏的头会改变对回路组成的判断。"
                )
                if doc:
                    notes.append(
                        f"干净输入首词元准确率 {d['accuracy']:.1%}。只与表 2 展示的两个位置正向头比较，图中保留全部位置。"
                    )
                if task == "ioi":
                    groups = ["9.6 9.9 10.0", "0.1 3.0", "7.3 7.9 8.6 8.10", "10.7 11.10", "5.5 6.9"]
                    for t, tag in enumerate(tags):
                        got = {h.lstrip("-") for h in headsets(self.data[task, 42, tag]["e"][:, m])[0]}
                        notes.append(
                            f"表 1 {tag}（NM、DT、SI、负 NM、Induction）　"
                            + "、".join(f"{len(got & set(g.split()))}/{len(g.split())}" for g in groups)
                        )
                self.record(
                    start + m, "；".join(scores), exact, note, cmd, setup, "\n".join(notes), maps=maps
                )
        self.ioi()

    def ioi(self):
        s, g = [self.data["ioi", 42, tag] for tag in TAGS]
        abc = self.data["abc", 42, "STR"]

        def record(i, result, ok, reason, detail="", maps=None):
            self.record(
                i,
                result,
                ok,
                reason,
                "heads.py 42 ioi abc",
                "GPT-2 small，500 条混合 IOI。S2 替换为 IO 或嵌入加噪，ABC 将三个名字换成互异的新名字。另以种子 43 复测。",
                detail,
                maps=maps,
            )

        record(
            0,
            "用 500 条 IOI 样本验证干预流程",
            None,
            "原图缺少精确的提示集和度量设定，不能逐格比对。下图单独展示复测中的正负效应。",
            maps=[curve("S2 替换 · 归一化 Logit 差", s["e"][:, 1].reshape(12, 12))],
        )

        def prob(seed):
            a, b, c = [
                self.data[task, seed, tag]
                for task, tag in [("ioi", "STR"), ("ioi", "GN"), ("abc", "STR")]
            ]
            return np.array([a["clean"][:, 0].mean()] + [v["corrupt"][:, 0].mean() for v in (a, b, c)])

        ps = prob(42)
        show = lambda v: "，".join(f"{k} {n:.4%}" for k, n in zip(["干净", "STR", "GN", "ABC"], v))

        def interval(d):
            vals = d["clean"][:, 0] - d["corrupt"][:, 0]
            margin = 1.96 * vals.std(ddof=1) / np.sqrt(len(vals))
            return f"{vals.mean():.3f}（{vals.mean() - margin:.3f}–{vals.mean() + margin:.3f}）"

        paired = f"同提示正确答案概率降幅及近似 95% 区间，STR {interval(s)}、GN {interval(g)}。按提示近似独立，未按模板聚类。"
        record(
            7,
            show(ps),
            np.all(abs(ps - [0.481, 0.03, 0.129, 0.0005]) <= [0.02, 0.02, 0.02, 0.00025]),
            "替换和加噪均降低 IO 概率，三名全换时接近零。",
            "种子 43　" + show(prob(43)) + "。" + paired,
        )
        dup, noise = np.mean(g["clean_dup"]), np.mean(g["corrupt_dup"])
        record(
            11,
            f"0.10 对 S1 的注意力 {dup:.3f} → {noise:.3f}",
            noise < dup / 2 and all("-0.10" in headsets(g["e"][:, m])[0] for m in [0, 2]),
            "加噪后重复识别信号减弱。负效应不能直接解释为该头在干净输入中有害。",
            f"概率、归一化 Logit 差、KL 效应依次为 GN {g['e'][10].round(5).tolist()}，STR {s['e'][10].round(5).tolist()}。",
        )
        nm = lambda d, k: np.mean(d[k])
        base = nm(s, "clean_nm_IO")
        a, b = nm(g, "corrupt_nm_IO"), nm(g, "corrupt_nm_S")
        u, v = nm(s, "si_nm_IO"), nm(g, "si_nm_IO")
        record(
            12,
            f"IO 注意力由干净 {base:.3f} 变为 GN {a:.3f}，修补后 STR {u:.3f}、GN {v:.3f}",
            abs(u - base) < abs(v - base) and u > v,
            "恢复 SI 的值向量后，STR 更接近干净分布。",
            f"GN 对 S1 为 {b:.3f}。STR 修补前对 IO、S1 为 {nm(s, 'corrupt_nm_IO'):.3f}、{nm(s, 'corrupt_nm_S'):.3f}。",
        )
        u, v = [
            (np.mean(d["si"], 0)[1] - d["corrupt"][:, 1].mean())
            / (d["clean"][:, 1] - d["corrupt"][:, 1]).mean()
            for d in [s, g]
        ]
        record(
            13,
            f"STR {u:.3f}，GN {v:.3f}",
            abs(u - 1.04) <= 0.05 and abs(v - 0.49) <= 0.05,
            "联合修补在替换条件下恢复较多。",
            "同时修补 7.3、7.9、8.6、8.10 的值向量，使用批均值之差的比值。",
        )
        p = s["e"][:, 0]
        cutoff = p.mean() - 2 * p.std()
        record(
            14,
            f"11.10 效应 {p[142]:.4f}，负向阈值 {cutoff:.4f}",
            p[142] > cutoff and p[142] < 0 and "-11.10" in headsets(s["e"][:, 1])[0],
            "负向头在概率度量中漏检，接近零的基线限制了能观察到的负向幅度。",
            f"全头均值 {p.mean():.4f}，标准差 {p.std():.4f}，理论下界 {-ps[1]:.4f}。",
        )
        for m in [0, 1]:
            v = abc["e"][:, m]
            hits = len({"-10.7", "-11.10"} & headsets(v)[0])
            record(
                15 + m,
                f"负向头检出 {hits}/2，10.7 为 {v[127]:.6f}，11.10 为 {v[142]:.6f}",
                hits == 2 * m,
                "三名全换后，概率和 Logit 差得出了不同的负向头判断。",
                maps=[curve("ABC", v.reshape(12, 12))],
            )

    def mlp(self, key, task, width, seed=42):
        name = f"{key}-{task}-{seed}-bos1"
        d = self.read(name + "-base")
        p = self.read(name + f"-w{width}")
        n = len(d["examples"])
        layers = {"xl": 48, "large": 36, "j": 28}[key]
        if (d["model"], d["task"], d["seed"], d["bos"], p["width"]) != (key, task, seed, True, width):
            raise ValueError(name)
        if (task == "facts" and n != 290) or not 0 < n <= (290 if task == "facts" else 200):
            raise ValueError(n)
        clean = finite(d["clean"], (n, 4))
        base = np.stack([finite(d[k + "_base"], (n, 4)) for k in ("str", "gn")])
        if task == "facts" and not np.allclose(base[0, :, 2], clean[np.arange(n) ^ 1, 0]):
            raise ValueError("配对不一致")
        indices = p["positions"]
        lengths = [len(r[0]) for r in d["examples"]]
        allpos = task == "facts" and key != "large" and width != 1
        if task == "facts":
            expected = [
                [i, j]
                for i, row in enumerate(d["examples"])
                for j in (range(1, lengths[i]) if allpos else row[4][-1:])
            ]
            if indices != expected:
                raise ValueError("词元覆盖不完整")
        elif len(indices) != n or len(set(i for i, k in indices)) != n or not np.all(clean[:, 3] == 1):
            raise ValueError("算术筛选不一致")
        raw = finite(p["patched"], (layers, 2, len(indices), 3))
        ids = np.array(indices)[:, 0] if task == "facts" else np.arange(n)
        diff = raw - base[None, :, ids, :3]
        diff[:, :, :, 1] /= (clean[None, :, 1] - base[:, :, 1]).mean(-1)[None, :, None]
        if task != "facts":
            a = diff[:, :, :, 0] / base[None, :, :, 0]
            b = -diff[:, :, :, 2] / raw[:, :, :, 2]
            diff[:, :, :, 2] = (a + b) / 2
            return diff.mean(2), base, a, b
        if not allpos:
            return diff.mean(2), clean
        groups = [[] for _ in range(6)]
        for index, (i, k) in enumerate(indices):
            last = d["examples"][i][4][-1]
            g = (
                0
                if k == 1
                else 1
                if k < last
                else 2
                if k == last
                else 3
                if k == last + 1
                else 5
                if k == lengths[i] - 1
                else 4
            )
            groups[g].append(index)
        grid = np.stack([diff[:, :, g, :].mean(2) for g in groups], 2)
        return grid, clean

    def facts(self, models):
        clean_scores = []
        labels = "行依次为主体首词、中间词、末词、后继词、其余词、句末。每行按实际词元数求均值。"
        for key in models:
            widths = {"large": [3, 5], "xl": [1, 3, 5, 10], "j": [5]}[key]
            name = {"large": "GPT-2 large", "xl": "GPT-2 XL", "j": "GPT-J"}[key]
            results = {}
            grids = {}
            for w in widths:
                v, clean = self.mlp(key, "facts", w)
                if v.ndim == 4:
                    grids[w] = v
                    v = v[:, :, 2, :]
                results[w] = v
            clean_scores.append(clean.mean(0)[:2])
            setup = f"{name}，PairedFacts 全部 145 对双向输入，含起始符。FP16，种子 42。对主体全部词元加噪或交换配对。边界处截断窗口。"

            def record(i, msg, ok, note, detail="", series=None, maps=None):
                self.record(
                    i, msg, ok, note, f"mlp.py {key} fast-{key} facts", setup, detail, series, maps
                )

            for m in [0, 1]:
                if key != "j":
                    lines = []
                    stats = []
                    factors = []
                    for w, a in results.items():
                        peaks = a[3:, :, m].max(0)
                        loc = a[3:, :, m].argmax(0) + 3
                        ratio = peaks[1] / peaks[0]
                        if w != 1:
                            factors.append(ratio)
                        stats.append(
                            f"窗口 {w}　STR 第 {loc[0]} 层 {peaks[0]:.4f}，GN 第 {loc[1]} 层 {peaks[1]:.4f}，比值 {ratio:.2f}。"
                        )
                        lines.extend(curve(f"{tag} 窗口 {w}", a[:, t, m]) for t, tag in enumerate(TAGS))
                    layer = results[5][3:, 1, m].argmax() + 3
                    ok = (
                        all(v > 1 for v in factors)
                        if key == "large"
                        else all(2 <= v <= 5 for v in factors) and abs(layer - 16) <= 3
                    )
                    record(
                        (19 if key == "large" else 3) + m,
                        f"窗口 5 的 GN 峰在第 {layer} 层，跨窗口比值 "
                        + "、".join(f"{f:.2f}" for f in factors),
                        ok,
                        "加噪条件下峰值更高。" if min(factors) > 1 else "不同窗口下峰值强弱不一致。",
                        "按原文排除最初三层，比较峰值高度。\n" + "\n".join(stats),
                        lines,
                    )
                if key == "xl":
                    ratios = []
                    lines = []
                    details = []
                    for w in [3, 5, 10]:
                        y = results[w][:, :, m]
                        z = np.stack(
                            [
                                results[1][max(0, c - w // 2) : c + (w - 1) // 2 + 1, :, m].sum(0)
                                for c in range(len(y))
                            ]
                        )
                        band = slice(3 + w // 2, 31)
                        r = y[band].max(0) / z[band].max(0)
                        ratios.extend(r)
                        for t, tag in enumerate(TAGS):
                            lines.extend(
                                [
                                    curve(f"{tag} 窗口 {w} 联合", y[:, t]),
                                    curve(f"{tag} 窗口 {w} 求和", z[:, t]),
                                ]
                            )
                            details.append(f"{tag} 窗口 {w}　联合峰 / 求和峰 {r[t]:.3f}")
                    count = sum(r >= 1.2 for r in ratios)
                    numeric_match = m != 0 or np.all(
                        abs(np.array(ratios[1::2]) / [1.4, 1.75, 1.59] - 1) <= 0.10
                    )
                    record(
                        17 + m,
                        f"{count}/6 组联合峰至少增加 20%，GN 倍数 "
                        + "、".join(f"{v:.2f}" for v in ratios[1::2]),
                        count > 3 and numeric_match,
                        "联合修补与单层相加得到不同峰值，差异随窗口和扰动方式变化。",
                        "中间层区间原文未明示，此处取窗口左端不早于第 3 层、中心不晚于第 30 层。\n"
                        + "\n".join(details),
                        lines,
                    )
                if grids:
                    ratios = grids[5][:, :, 2, :2].sum(0) / grids[5][:, :, 1, :2].sum(0)
                    maps = [
                        curve(f"{tag} 窗口 {w}", g[:, t, :, m].T)
                        for w, g in grids.items()
                        for t, tag in enumerate(TAGS)
                    ]
                    yes = bool(np.all(ratios[:, 0] > ratios[:, 1]))
                    if key == "xl":
                        yes = yes and np.all(
                            abs(ratios[:, m] / np.array([[4.33, 1.22], [1.74, 0.77]])[:, m] - 1) <= 0.10
                        )
                    record(
                        (5 if key == "xl" else 21) + m,
                        "窗口 5，末词 / 中间词效应总和　"
                        + "，".join(f"{k} {v:.3f}" for k, v in zip(TAGS, ratios[:, m])),
                        yes,
                        "概率比 Logit 差更强调主体末词。"
                        if np.all(ratios[:, 0] > ratios[:, 1])
                        else "两种扰动未同时支持末词效应的排序。",
                        labels,
                        maps=maps,
                    )
        if models == ["xl", "large", "j"]:
            for i, target in enumerate([[0.49, 0.411, 0.501], [6.85, 5.88, 7.36]]):
                val = np.array(clean_scores)[:, i]
                self.record(
                    1 + i,
                    "，".join(f"{k} {v:.4f}" for k, v in zip(["XL", "large", "GPT-J"], val)),
                    np.all(abs(val - target) < [0.005, 0.05][i]),
                    "三模型按配对原始答案直接测量，未筛掉答错的样本。",
                    "mlp.py xl fast-xl facts",
                    "依次使用 xl、large、j 三种模型，原始 290 条提示，配对顺序与源文件相同。",
                    "另运行 python mlp.py large fast-large facts 和 python mlp.py j fast-j facts。",
                )

    def math(self):
        detail = [[] for _ in range(4)]
        lines = [[] for _ in range(4)]
        flags = []
        ops = [("add", "加法"), ("sub", "减法"), ("mul", "乘法")]
        for prefix, seed, setting in [
            ("tight-", 42, "紧凑"),
            ("tight-", 43, "紧凑复测"),
            ("", 42, "带空格"),
        ]:
            peaks = []
            for key, label in ops:
                v, base, a, b = self.mlp("j", prefix + key, 1, seed)
                peak = v.max(0)
                peaks.append(peak)
                title = f"{setting} {label}"
                denom = np.median(base[:, :, 0], axis=1)
                for m in range(3):
                    desc = "，".join(
                        f"{tag} 第 {v[:, t, m].argmax()} 层 {peak[t, m]:.5g}"
                        for t, tag in enumerate(TAGS)
                    )
                    detail[m].append(f"{title}（保留 {a.shape[-1]}/200）　{desc}")
                    lines[m].extend(curve(f"{title} {tag}", v[:, t, m]) for t, tag in enumerate(TAGS))
                detail[3].append(
                    f"{title}　正确答案概率中位数 STR {denom[0]:.3g}、GN {denom[1]:.3g}。STR 第一、二项各自均值峰为 {a[:, 0].mean(1).max():.4g}、{b[:, 0].mean(1).max():.4g}。"
                )
                lines[3].extend(
                    [curve(title + " 第一项", a[:, 0].mean(1)), curve(title + " 第二项", b[:, 0].mean(1))]
                )
                if setting == "紧凑":
                    flags.append(denom[0] < denom[1] and a[:, 0].mean(1).max() > b[:, 0].mean(1).max())
            if setting == "紧凑":
                primary = np.stack(peaks)
        ratios = primary[:, 0] / primary[:, 1]
        for m in range(4):
            if m < 2:
                msg = "加、减、乘的 STR / GN 峰值比为 " + "、".join(f"{f:.2f}" for f in ratios[:, m])
                ok = ratios[0, m] > 1 and ratios[1, m] > 1 and abs(ratios[2, m] - 1) < 0.25
                note = "紧凑格式下加减法的 STR 峰更强。乘法按峰值差 25% 以内判为接近。峰高不能完全代表集中度。"
            elif m == 2:
                msg = "加、减、乘的 STR 峰值为 " + "、".join(f"{x:.1f}" for x in primary[:, 0, m])
                ok = bool(
                    np.all((primary[:, 0, 2] > [600, 250, 3]) & (primary[:, 0, 2] < [6000, 2500, 30]))
                )
                note = "按图轴上限的十分之一至上限粗检数量级。" + (
                    "三类运算均在图示范围。" if ok else "与图示数量级存在明显偏差。"
                )
            else:
                msg = f"{sum(flags)}/3 种运算同时出现较小分母和第一项占优"
                ok = all(flags)
                note = "小分母使相对效应对少数样本敏感，不能据此推断该层承担了同等比例的计算。"
            self.record(
                23 + m,
                msg,
                ok,
                note,
                "mlp.py j fast-j add sub mul tight-add tight-sub tight-mul",
                "GPT-J，双示例，每种运算抽取 200 条，只保留首词元预测正确的题。主结果采用格式诊断后选择的紧凑写法，独立复测设置 AP_SEED=43。保留带空格写法。加减法 1–250，乘法 1–23，负号可能是独立词元。两个运算数均按原分布重抽，要求答案首词元不同。",
                "\n".join(detail[m]),
                series=lines[m],
            )
        rows = self.read("format-diagnostic")["rows"]
        if len(rows) != 2400:
            raise ValueError("格式对照缺少样本")
        notes = []
        counts = {}
        for key, op in ops:
            for sp in [[1, 1], [0, 0], [1, 0], [0, 1]]:
                group = [x for x in rows if x["name"] == key and x["spaces"] == sp]
                if len(group) != 200 or {x["i"] for x in group} != set(range(200)):
                    raise ValueError(key)
                first = sum(x["a"][0] == x["pred"][0] for x in group)
                exact = sum(x["a"] == x["pred"] for x in group)
                counts[key, tuple(sp)] = (first, exact)
                notes.append(
                    f"{op}，算式与答案前的空格数 {sp}　首词元正确 {first}/200，全部目标词元正确 {exact}/200。"
                )
        self.items.append(
            dict(
                title="算术提示空格与负号分词是否改变样本筛选",
                kind="机制分析",
                diagnostic=True,
                reference="本次追加诊断，同一批题配对比较。",
                pages=[],
                trials=[],
            )
        )
        loose = counts["add", (1, 1)][1]
        tight = counts["add", (0, 0)][1]
        sf, se = counts["sub", (1, 1)]
        self.record(
            36,
            f"同一批加法题，完整答对由 {loose}/200 变为 {tight}/200",
            tight > loose,
            f"空格改变分词及通过筛选的题目。带空格减法中首词元正确 {sf} 题，完整正确 {se} 题。主结果对提示格式敏感。",
            "arithmetic_check.py",
            "三类运算 × 200 道题 × 4 种格式。逐个核对目标词元，不要求生成结束符。",
            "\n".join(notes),
        )

    def finish(self):
        self.job.update(
            value="有价值",
            conclusion="同一模型换用不同扰动或指标，会改变定位到的注意力头。概率下界会掩盖负效应，联合修补的峰值也可能高于逐层效应之和。未能完整复现论文的逐头名单、部分峰值倍数及算术相对效应量级。",
            evidence=self.job["evidence"]
            + " GPT-J 每种运算每组 200 条，另用 2,400 条输入做格式对照。归一化差值采用均值之差的比值。不同提示可能重复使用主体，不能视作独立跨模型重复。",
            critique=self.job["critique"]
            + " 算术紧凑格式在初次诊断后选定。首词元命中不保证整题正确，极小分母会放大误差。量级不一致不能直接归咎于论文机制。",
        )
