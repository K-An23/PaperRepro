"""Shared execution harness appended to an inspected DeepSeek implementation."""

import argparse
import gzip
import hashlib
import json
import math
import os
import random
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

try:
    import torch
except ImportError:
    torch = None


# Supplied by the reviewed source and metadata prepended by pdf_agent.
if TYPE_CHECKING:
    PLAN: dict = {}
    SETTINGS: dict = {}

    def build_model(variant): ...
    def build_optimizer(model): ...
    def loss_fn(logits, targets): ...
    def run_experiment(variant, seed, data_dir, device): ...


MNIST = {
    "train-images-idx3-ubyte.gz": "440fcabf73cc546fa21475e81ea370265605f56be210a4024d2ca8f203523609",
    "train-labels-idx1-ubyte.gz": "3552534a0a558bbed6aed32b30c495cca23d567ec52cac8be1a0730e8010255c",
    "t10k-images-idx3-ubyte.gz": "8d422c7b0a1c1c79245a5bcf07fe86e33eeafee792b84584aec276f5a2dbc4e6",
    "t10k-labels-idx1-ubyte.gz": "f7ae60f92e00ec6debd23a6088c31dbd2371eca3ffa0defaefb259924204aec6",
}


def prepared_asset(name):
    paths = json.loads(os.environ.get("PAPER_REPRO_SETTINGS", "{}")).get("assets", {})
    if name not in paths:
        raise ValueError("Missing prepared asset: " + name)
    return Path(paths[name])


def load_prepared_causal_lm(name, device):
    from transformers import AutoModelForCausalLM, AutoTokenizer

    path = prepared_asset(name)
    tokenizer = AutoTokenizer.from_pretrained(path, local_files_only=True, trust_remote_code=False)
    model = AutoModelForCausalLM.from_pretrained(
        path, local_files_only=True, trust_remote_code=False, use_safetensors=True,
    )
    return model.to(device).eval(), tokenizer


def load_mnist(device, binary):
    arrays = []
    for name, digest in MNIST.items():
        raw = (Path("data/mnist") / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("MNIST digest mismatch " + name)
        image = "images" in name
        arr = np.frombuffer(gzip.decompress(raw), np.uint8, offset=16 if image else 8).copy()
        value = torch.from_numpy(arr).to(device)
        if image:
            value = value.view(-1, 1, 28, 28).float().div_(255)
            if binary:
                value = (value >= 0.5).float()
        else:
            value = value.long()
        arrays.append(value)
    return arrays


def train_mnist(variant, seed, device, arrays):
    x, y, test_x, test_y = arrays
    model = build_model(variant).to(device)
    model.train()
    opt = build_optimizer(model)
    batch = SETTINGS["batch_size"]
    steps = SETTINGS["steps"]
    generator = torch.Generator(device=device).manual_seed(seed)
    # Identical shuffled mini-batches for matching seeds in each arm.
    count = len(y) // batch
    epochs = (steps + count - 1) // count
    indices = torch.cat(
        [torch.randperm(len(y), generator=generator, device=device)[: count * batch] for _ in range(epochs)]
    ).reshape(-1, batch)
    ids = indices[0].clone()

    def update():
        opt.zero_grad(set_to_none=True)
        objective = loss_fn(model(x.index_select(0, ids)), y.index_select(0, ids))
        objective.backward()
        opt.step()
        return objective

    graph = None
    interval = max(1, steps // 5)
    for i in range(steps):
        ids.copy_(indices[i])
        if i == 5 and SETTINGS["graph"] and device == "cuda":
            # Warmup updates count towards the exact budget. Capture itself does
            # not execute kernels, so replay once for this iteration too.
            graph = torch.cuda.CUDAGraph()
            with torch.cuda.graph(graph, stream=torch.cuda.current_stream()):
                last_loss = update()
        if graph is None:
            last_loss = update()
        else:
            graph.replay()
        if (i + 1) % interval == 0 or i + 1 == steps:
            if not math.isfinite(float(last_loss)):
                raise FloatingPointError("non-finite training loss")
            model.eval()
            with torch.no_grad():
                correct = sum(
                    (model(xx).argmax(1) == yy).sum() for xx, yy in zip(test_x.split(512), test_y.split(512))
                )
                score = correct.item() * 100 / len(test_y)
            print("CURVE", seed, i + 1, score, flush=True)
            model.train()
    return score


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--variant", required=True)
    parser.add_argument("--seeds", type=int, nargs="+", required=True)
    args = parser.parse_args()
    arm = next(item for item in PLAN["arms"] if item["variant"] == args.variant)
    if torch is None and SETTINGS["profile"] == "mnist":
        raise RuntimeError("MNIST execution requires PyTorch on the execution host")
    device = "cuda" if torch is not None and torch.cuda.is_available() else "cpu"
    print("DEVICE", device, getattr(torch, "__version__", "numpy"), flush=True)
    if device == "cuda" and SETTINGS["graph"]:
        torch.cuda.set_stream(torch.cuda.Stream())
    arrays = load_mnist(device, SETTINGS["binary"]) if SETTINGS["profile"] == "mnist" else None
    scores = []
    for seed in args.seeds:
        random.seed(seed)
        np.random.seed(seed)
        if torch is not None:
            torch.manual_seed(seed)
        if arrays:
            score = train_mnist(args.variant, seed, device, arrays)
        else:
            score = run_experiment(args.variant, seed, Path("data"), device)
        scores.append(float(score))
    print(
        "PAPER_REPRO_METRIC:",
        json.dumps(
            dict(
                dataset=PLAN["dataset"],
                metric_name=PLAN["metric"],
                variant_name=args.variant,
                experiment_type=arm["kind"],
                higher_is_better=PLAN["higher_is_better"],
                seeds=args.seeds,
                repro_values=scores,
            ),
            allow_nan=False,
        ),
    )


if __name__ == "__main__":
    main()
