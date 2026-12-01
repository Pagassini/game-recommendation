"""Inferência batch independente; não prepara features nem ajusta o modelo."""

import json
from pathlib import Path

import pandas as pd

from game_rec.artifacts import load_model
from game_rec.evaluation import histories
from game_rec.training import read_features


def enrich(recommendations, catalog):
    frame = pd.DataFrame(recommendations)
    if frame.empty:
        return pd.DataFrame(
            columns=[
                "item_id",
                "rank",
                "score",
                "reason",
                "game_title",
                "steam_appid",
                "app_type",
                "store_url",
            ]
        )
    frame = frame.merge(catalog, on="item_id", how="left", validate="m:1")
    if frame.game_title.isna().any() or not frame.app_type.eq("game").all():
        raise ValueError("Saída contém item fora do catálogo de jogos confirmados")
    if frame.item_id.duplicated().any():
        raise ValueError("Jogo/edição canônica duplicada na saída")
    return frame


def build_batch(feature_dir, training_dir, output_dir):
    feature_dir, training_dir, output = Path(feature_dir), Path(training_dir), Path(output_dir)
    output.mkdir(parents=True, exist_ok=False)
    report = json.loads((training_dir / "training_report.json").read_text(encoding="utf-8"))
    contract = json.loads((training_dir / "model" / "input_contract.json").read_text())
    source = json.loads((feature_dir / "feature_report.json").read_text())
    if (
        not report["publish_allowed"]
        or source["feature_snapshot_id"] != contract["feature_snapshot_id"]
    ):
        raise ValueError("Modelo reprovado ou snapshot de features incompatível")
    model = load_model(training_dir / "model", require_integrity="artifact_hashes" in report)
    if report.get("artifact_hashes") and report["artifact_hashes"] != json.loads(
        (training_dir / "model/integrity.json").read_text()
    ):
        raise ValueError("Integridade do modelo difere do relatório de treinamento")
    frame = read_features(feature_dir)
    catalog = pd.read_csv(feature_dir / "game_catalog.csv", dtype={"item_id": str})
    users = pd.read_csv(feature_dir / "user_registry.csv", dtype=str).user_id
    profiles = histories(frame)
    rows = []
    for user in users:
        profile = profiles.get(user, [])
        recs = enrich(model.recommend(profile, report["config"]["top_k"]), catalog)
        if set(recs.item_id).intersection(profile):
            raise ValueError("Jogo conhecido na saída")
        rows.extend(recs.assign(user_id=user).to_dict("records"))
    recommendations = pd.DataFrame(rows)
    if recommendations.empty:
        raise ValueError("Batch vazio")
    recommendations.to_csv(output / "recommendations.csv", index=False)
    metrics = {
        "feature_snapshot_id": source["feature_snapshot_id"],
        "rows": len(recommendations),
        "users": int(recommendations.user_id.nunique()),
        "cold_start_users": int(sum(not profiles.get(user) for user in users)),
        "fallback_fraction": float(recommendations.reason.eq("popularity").mean()),
        "catalog_coverage": float(recommendations.item_id.nunique() / len(catalog)),
        "confirmed_game_fraction": float(recommendations.app_type.eq("game").mean()),
    }
    (output / "batch_report.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    return metrics
