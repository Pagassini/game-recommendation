"""Auditoria independente da publicação, do ponteiro e da integridade das explicações."""

import argparse
import json
from pathlib import Path

from game_rec.naming import Names
from scripts.databricks_client import CLI, ROOT, save_state, sql
from scripts.verify_storage import main as verify_base


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=ROOT / "outputs/release-state.json")
    parser.add_argument("--cli", default="databricks")
    parser.add_argument("--profile", default="game-rec")
    args = parser.parse_args()
    verify_base(["--state", str(args.state), "--cli", args.cli, "--profile", args.profile])
    state = json.loads(args.state.read_text(encoding="utf-8"))
    state["integration_verified"] = False
    save_state(args.state, state)
    pub = state["publication"]
    names = Names(catalog=state["catalog"], environment=state["environment"])
    cli = CLI(args.cli, args.profile, state["host"])
    warehouse = cli.api("get", "/api/2.0/sql/warehouses")["warehouses"]
    if len(warehouse) != 1:
        raise ValueError("Esperado o warehouse único do Free Edition")
    feature_version = int(pub["feature_report"]["delta_versions"]["user_game_features"])
    query = f"""WITH r AS (SELECT * FROM {names.table("serving", "user_game_recommendations")}),
    h AS (SELECT * FROM {names.table("serving", "dashboard_game_library")}),
    f AS (SELECT * FROM {names.table("features", "user_game_interaction_features")}
          VERSION AS OF {feature_version} WHERE feature_snapshot_id='{pub["feature_snapshot_id"]}'),
    x AS (SELECT x.* FROM {names.table("serving", "dashboard_recommendation_explanations")} x
      JOIN r ON x.publication_id=r.publication_id AND x.dataset_user_id=r.dataset_user_id
        AND x.item_id=r.item_id),
    c AS (SELECT c.* FROM {names.table("serving", "dashboard_recommendation_contributions")} c
      JOIN r ON c.publication_id=r.publication_id AND c.dataset_user_id=r.dataset_user_id
        AND c.item_id=r.item_id)
    SELECT
      (SELECT count(*) FROM {names.table("serving", "active_model_publication")}
       WHERE service_name='steam_games' AND publication_id='{pub["publication_id"]}')
         AS active_pointer,
      (SELECT count(*) FROM x) AS explanations,
      (SELECT count(*) FROM c) AS contribution_terms,
      (SELECT count(*) FROM r JOIN x ON r.dataset_user_id=x.dataset_user_id AND r.item_id=x.item_id
       WHERE r.reason!='popularity' AND abs(r.score-x.raw_model_score)>2e-6+2e-5*abs(r.score))
         AS score_mismatches,
      (SELECT count(*) FROM c LEFT ANTI JOIN h
       ON c.dataset_user_id=h.dataset_user_id AND c.history_item_id=h.item_id) AS absent_history,
      (SELECT count(*) FROM f LEFT ANTI JOIN h
       ON f.dataset_user_id=h.dataset_user_id AND f.item_id=h.item_id) AS missing_history_pairs,
      (SELECT count(*) FROM h LEFT ANTI JOIN f
       ON f.dataset_user_id=h.dataset_user_id AND f.item_id=h.item_id) AS extra_history_pairs,
      (SELECT count(*) FROM h JOIN f
       ON f.dataset_user_id=h.dataset_user_id AND f.item_id=h.item_id
       WHERE abs(h.hours-f.playtime_hours)>1e-6) AS history_hours_mismatches,
      (SELECT count(*) FROM {names.table("serving", "publication_monitoring_versions")}
       WHERE publication_id='{pub["publication_id"]}') AS monitoring_records
    """
    response = sql(cli, state, args.state, warehouse[0]["id"], query, reuse_completed=False)
    result = dict(
        zip(
            [c["name"] for c in response["manifest"]["schema"]["columns"]],
            response["result"]["data_array"][0],
        )
    )
    expected = {
        "active_pointer": 1,
        "explanations": pub["batch_report"]["rows"],
        "contribution_terms": pub["explanation_validation"]["contribution_rows"],
        "score_mismatches": 0,
        "absent_history": 0,
        "missing_history_pairs": 0,
        "extra_history_pairs": 0,
        "history_hours_mismatches": 0,
        "monitoring_records": 1,
    }
    for key, value in expected.items():
        if str(result[key]) != str(value):
            raise ValueError(f"Auditoria divergiu: {key}: {result[key]} != {value}")
    readiness_path = ROOT / "outputs" / f"readiness-{pub['publication_id']}.json"
    cli.call(
        "fs",
        "cp",
        "dbfs:"
        + state["release_directory"].split("/releases/")[0]
        + "/runs/"
        + pub["publication_id"]
        + "/readiness.json",
        str(readiness_path),
        "--overwrite",
    )
    readiness = json.loads(readiness_path.read_text(encoding="utf-8"))
    if (
        not readiness["ready"]
        or readiness["publication_id"] != pub["publication_id"]
        or readiness["artifact_hashes"] != pub["training_report"]["artifact_hashes"]
        or readiness["feature_snapshot_id"] != pub["feature_snapshot_id"]
    ):
        raise ValueError("Manifesto de prontidão incompatível")
    state.update(integration_verified=True, release_audit_verified=True, release_audit=result)
    save_state(args.state, state)
    save_state(
        ROOT / "outputs/audit/release-validation.json",
        {
            "publication_id": pub["publication_id"],
            "run_page_url": state["run_page_url"],
            "storage_audit": state["storage_audit"],
            "release_audit": result,
            "readiness": readiness,
            "promotion": pub["training_report"]["promotion"],
        },
    )
    save_state(ROOT / "outputs/audit/training-report.json", pub["training_report"])
    print(json.dumps({"release_audit_verified": True, "release_audit": result}, indent=2))


if __name__ == "__main__":
    main()
