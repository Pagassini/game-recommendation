"""Exercita o projeto com dados sintéticos; sem rede, conta Steam ou Databricks."""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from game_rec.batch import build_batch
from game_rec.features import prepare_features
from game_rec.training import train_model

ROOT = Path(__file__).resolve().parents[1]


def run_smoke(output, config_path=ROOT / "config/ease.json"):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    rng = np.random.default_rng(42)
    apps = [{"appid": 1000 + i, "name": f"Jogo {1000 + i}", "type": "game"} for i in range(96)]
    (output / "apps.json").write_text(json.dumps(apps), encoding="utf-8")
    pd.DataFrame(apps)[["appid", "name"]].to_csv(output / "historical.csv", index=False)
    (output / "policy.csv").write_text(
        "source_title,appid,canonical_appid,canonical_title,decision,reason,evidence_url\n"
    )
    events = []
    for user in range(480):
        for item in rng.choice(np.arange((user % 8) * 12, (user % 8 + 1) * 12), 7, replace=False):
            events.extend(
                [
                    (str(100000 + user), apps[item]["name"], "purchase", 1, 0),
                    (str(100000 + user), apps[item]["name"], "play", float(user % 40), 0),
                ]
            )
    pd.DataFrame(events).to_csv(output / "events.csv", index=False, header=False)
    features = output / "features"
    prepare_features(
        output / "events.csv",
        output / "apps.json",
        output / "historical.csv",
        output / "policy.csv",
        features,
    )
    config = json.loads(Path(config_path).read_text(encoding="utf-8"))
    config.update(min_partition_users=5, require_equivalence=False)
    training = train_model(features, output / "training", config)
    if not training["publish_allowed"]:
        raise RuntimeError("O smoke sintético não passou nas validações")
    batch = build_batch(features, output / "training", output / "batch")
    result = {
        "synthetic": True,
        "users": batch["users"],
        "recommendations": batch["rows"],
        "confirmed_game_fraction": batch["confirmed_game_fraction"],
        "artifact_roundtrip": training["artifact_roundtrip"],
    }
    (output / "smoke-result.json").write_text(json.dumps(result, indent=2))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "outputs/smoke")
    args = parser.parse_args()
    print(json.dumps(run_smoke(args.output), indent=2))


if __name__ == "__main__":
    main()
