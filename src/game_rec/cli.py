"""CLI da versão atual: contratos separados de features, treino e batch."""

import argparse
import json

from game_rec.batch import build_batch
from game_rec.features import prepare_features
from game_rec.training import train_model


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    stages = parser.add_subparsers(dest="stage", required=True)
    features = stages.add_parser("features")
    for flag in ["events", "apps", "historical", "policy", "output"]:
        features.add_argument("--" + flag, required=True)
    train = stages.add_parser("train")
    train.add_argument("--features", required=True)
    train.add_argument("--output", required=True)
    train.add_argument("--config", default="config/ease.json")
    train.add_argument("--incumbent", help="Referência EASE exportada; opcional no primeiro treino")
    batch = stages.add_parser("batch")
    for flag in ["features", "training", "output"]:
        batch.add_argument("--" + flag, required=True)
    args = parser.parse_args()
    if args.stage == "features":
        report = prepare_features(args.events, args.apps, args.historical, args.policy, args.output)
    elif args.stage == "train":
        from pathlib import Path

        config = json.loads(Path(args.config).read_text(encoding="utf-8"))
        incumbent = (
            json.loads(Path(args.incumbent).read_text(encoding="utf-8")) if args.incumbent else None
        )
        report = train_model(args.features, args.output, config, incumbent)
    else:
        report = build_batch(args.features, args.training, args.output)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if report.get("publish_allowed") is False:
        raise SystemExit("Gate de qualidade reprovado; não execute batch/publicação")


if __name__ == "__main__":
    main()
