"""Synthetic reference scores. Fit a linear classifier with an interaction and a nuisance feature."""
# PAPER_REPRO_PLAN: {"dataset":"synthetic-interaction","metric":"accuracy","seeds":[42,123,456,789,987],"arms":[{"kind":"main","variant":"full","paper_value":94.0},{"kind":"ablation","variant":"no_noise","paper_value":90.0},{"kind":"diagnostic","variant":"no_product","hypothesis":"移除乘积特征会降低准确率"}]}

import argparse
import json

import torch

parser = argparse.ArgumentParser()
parser.add_argument("--seeds", type=int, nargs="+", required=True)
parser.add_argument("--variant", choices=["full", "no_noise", "no_product"], required=True)
args = parser.parse_args()
device = "cuda" if torch.cuda.is_available() else "cpu"
print("Running on", torch.cuda.get_device_name() if device == "cuda" else device)
values = []
for seed in args.seeds:
    torch.manual_seed(seed)
    x = torch.randn(4096, 3, device=device)
    product = x[:, 0] * x[:, 1]
    y = torch.sign(product)
    features = torch.stack([x[:, 0], x[:, 1], x[:, 2], product], dim=1)
    if args.variant == "no_noise":
        features[:, 2] = 0
    if args.variant == "no_product":
        features[:, 3] = 0
    train = features[:3072]
    weights = torch.linalg.solve(train.T @ train + torch.eye(4, device=device), train.T @ y[:3072])
    accuracy = ((features[3072:] @ weights).sign() == y[3072:]).float().mean()
    values.append(round(accuracy.item() * 100, 6))
print(
    "PAPER_REPRO_METRIC:",
    json.dumps(
        dict(
            dataset="synthetic-interaction",
            metric_name="accuracy",
            seeds=args.seeds,
            variant_name=args.variant,
            experiment_type=dict(full="main", no_noise="ablation", no_product="diagnostic")[args.variant],
            repro_values=values,
        )
    ),
)
