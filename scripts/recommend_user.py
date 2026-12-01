"""Recomenda a partir da biblioteca real por appid, mesmo fora do dataset de treino."""

import argparse
import json
from pathlib import Path

import pandas as pd

from game_rec.artifacts import load_model
from game_rec.batch import enrich
from game_rec.catalog import ownership_items
from game_rec.data import file_sha256
from game_rec.steam_identity import fetch_owned_games, owned_appids, parse_steamid64


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--steam-id", required=True)
    parser.add_argument("--feature-dir", required=True, type=Path)
    parser.add_argument("--model-dir", required=True, type=Path)
    parser.add_argument("--policy", type=Path)
    parser.add_argument(
        "--owned-games", type=Path, help="JSON GetOwnedGames; sem enviar credenciais"
    )
    args = parser.parse_args()
    feature_report = json.loads((args.feature_dir / "feature_report.json").read_text())
    contract = json.loads((args.model_dir / "input_contract.json").read_text())
    if feature_report["feature_snapshot_id"] != contract["feature_snapshot_id"]:
        raise ValueError("Features e modelo pertencem a snapshots diferentes")
    policy = args.policy or args.feature_dir / "catalog_policy.csv"
    if file_sha256(policy) != feature_report["hashes"]["policy"]:
        raise ValueError("Política de normalização de posse difere do treino")
    identity = parse_steamid64(args.steam_id)
    library = (
        json.loads(args.owned_games.read_text(encoding="utf-8"))
        if args.owned_games
        else fetch_owned_games(identity["steamid64"])
    )
    appids = owned_appids(library)
    catalog = pd.read_csv(args.feature_dir / "game_catalog.csv", dtype={"item_id": str})
    resolution = pd.read_csv(args.feature_dir / "catalog_resolution.csv", dtype={"item_id": str})
    profile = ownership_items(appids, resolution, policy)
    model = load_model(args.model_dir, require_integrity=True)
    recs = enrich(model.recommend(profile, int(contract["top_k"])), catalog)
    print(
        json.dumps(
            {
                "identity": identity,
                "source": "supplied_current_owned_games",
                "owned_apps": len(appids),
                "known_model_games": len(set(profile) & model.index.keys()),
                "recommendations": recs.to_dict("records"),
            },
            indent=2,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
