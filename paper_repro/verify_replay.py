"""Standalone replay entry point copied into a reviewed experiment bundle."""

import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys


def main():
    os.chdir(Path(__file__).resolve().parent)
    spec = json.loads(Path("expected.json").read_text(encoding="utf8"))
    name = "src/experiment_" + spec["sha256"][:16] + ".py"
    if hashlib.sha256(Path(name).read_bytes()).hexdigest() != spec["sha256"]:
        raise SystemExit("Script digest changed")
    os.environ["PAPER_REPRO_SETTINGS"] = json.dumps(spec["settings"])
    if len(spec["commands"]) != len(spec["metrics"]) or not spec["metrics"]:
        raise SystemExit("Missing experiments")
    for cmd, metric in zip(spec["commands"], spec["metrics"]):
        args = cmd.split()
        if args[:2] != ["python", name]:
            raise SystemExit("Unexpected script")
        with subprocess.Popen(
            [sys.executable, "-X", "utf8", *args[1:]], stdout=subprocess.PIPE, encoding="utf8"
        ) as process:
            records = []
            for line in process.stdout:
                print(line, end="", flush=True)
                if line.strip().startswith("PAPER_REPRO_METRIC:"):
                    records.append(line.split(":", 1)[1])
            if process.wait() or len(records) != 1:
                raise SystemExit("Missing or duplicate result")
        actual = json.loads(records[0])
        for key in ("dataset", "metric_name", "experiment_type", "variant_name", "seeds", "higher_is_better"):
            if (
                actual.get(
                    key, True if key == "higher_is_better" else "main" if key == "experiment_type" else None
                )
                != metric[key]
            ):
                raise SystemExit("Experiment changed: " + key)
        values = actual["repro_values"]
        if len(values) != len(metric["seeds"]) or not all(
            math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-8) for a, b in zip(values, metric["repro_values"])
        ):
            raise SystemExit("Result drift: " + metric["variant_name"])
    print("REPLAY VERIFIED", len(spec["metrics"]))


if __name__ == "__main__":
    main()
