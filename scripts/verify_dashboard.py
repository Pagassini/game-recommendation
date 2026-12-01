"""Audita a publicação do dashboard e a correspondência com o histórico do modelo."""

import argparse
import json
from pathlib import Path

from scripts.databricks_client import CLI, ROOT, save_state, sql


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=ROOT / "outputs/dashboard-state.json")
    parser.add_argument("--source-state", type=Path, default=ROOT / "outputs/release-state.json")
    parser.add_argument("--cli", default="databricks")
    parser.add_argument("--profile", default="game-rec")
    args = parser.parse_args()
    state = json.loads(args.state.read_text(encoding="utf-8"))
    source = json.loads(args.source_state.read_text(encoding="utf-8"))
    prefix = f"{source['catalog']}.game_recommendation_{source['environment']}_serving."
    cli = CLI(args.cli, args.profile, source["host"])
    statement = f"""
    WITH r AS (SELECT * FROM {prefix}dashboard_recommendations),
    h AS (SELECT * FROM {prefix}dashboard_game_library),
    c AS (SELECT t.* FROM {prefix}dashboard_recommendation_contributions t
      JOIN r ON t.publication_id=r.publication_id
       AND t.dataset_user_id=r.dataset_user_id AND t.item_id=r.item_id)
    SELECT count(*) AS recommendations, count(DISTINCT dataset_user_id) AS users,
      min(publication_id) AS publication_id, count(DISTINCT publication_id) AS publications,
      sum(CASE WHEN raw_model_score IS NULL THEN 1 ELSE 0 END) AS missing_explanations,
      sum(CASE WHEN reason!='popularity'
        AND abs(raw_model_score-score)>2e-6+2e-5*abs(score) THEN 1 ELSE 0 END) AS score_mismatches,
      sum(CASE WHEN app_type IS NULL OR app_type!='game' THEN 1 ELSE 0 END) AS non_games,
      sum(CASE WHEN reason='popularity' THEN 1 ELSE 0 END) AS popularity_recommendations,
      (SELECT count(*) FROM h) AS library_pairs,
      (SELECT count(*) FROM r JOIN h
       ON r.dataset_user_id=h.dataset_user_id AND r.item_id=h.item_id) AS owned_recommendations,
      (SELECT count(*) FROM c LEFT ANTI JOIN h
       ON c.dataset_user_id=h.dataset_user_id AND c.history_item_id=h.item_id) AS absent_history,
      (SELECT count(*) FROM c JOIN r ON c.dataset_user_id=r.dataset_user_id AND c.item_id=r.item_id
       WHERE r.reason='popularity') AS invented_fallback_terms,
      (SELECT count(*) FROM c WHERE contribution<0) AS negative_terms
    FROM r
    """
    response = sql(cli, state, args.state, state["warehouse_id"], statement, reuse_completed=False)
    columns = [x["name"] for x in response["manifest"]["schema"]["columns"]]
    rows = response.get("result", {}).get("data_array", [])
    if len(rows) != 1 or response["manifest"].get("truncated"):
        raise ValueError("Auditoria incompleta")
    result = dict(zip(columns, rows[0]))
    publication = source["publication"]
    expected = {
        "recommendations": publication["batch_report"]["rows"],
        "users": publication["batch_report"]["users"],
        "publication_id": publication["publication_id"],
        "publications": 1,
        "library_pairs": publication["feature_report"]["eligible_pairs"],
        "missing_explanations": 0,
        "score_mismatches": 0,
        "non_games": 0,
        "owned_recommendations": 0,
        "absent_history": 0,
        "invented_fallback_terms": 0,
    }
    for field, value in expected.items():
        if str(result[field]) != str(value):
            raise ValueError(f"Auditoria divergiu: {field}: {result[field]} != {value}")
    published = cli.api(
        "get", "/api/2.0/lakeview/dashboards/" + state["dashboard_id"] + "/published"
    )
    if not published:
        raise ValueError("Dashboard não publicado")
    report = {
        "dashboard_id": state["dashboard_id"],
        "url": state["url"],
        "published": True,
        "explanation_validation": state["explanation_validation"],
        "dataset_checks": state["dataset_checks"],
        "sql_audit": result,
        "visual_verification": "Not performed; SQL data and published API definition audited",
    }
    save_state(ROOT / "outputs/audit/dashboard-validation.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
