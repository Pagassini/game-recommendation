"""Auditoria independente da view ativa, features persistidas e registro MLflow."""

import argparse
import json
import time
from pathlib import Path
from urllib.parse import urlencode

from game_rec.naming import Names
from scripts.databricks_client import CLI, save_state


def audit_sql(names, publication):
    # Identificadores vêm de Names; IDs só podem conter dígitos/hash fornecidos pelo Job.
    snapshot = publication["feature_snapshot_id"]
    if len(snapshot) != 64 or any(c not in "0123456789abcdef" for c in snapshot):
        raise ValueError("Snapshot inválido")
    view = names.table("serving", "user_game_recommendations")
    catalog = names.table("silver", "game_catalog")
    features = names.table("features", "user_game_interaction_features")
    raw = names.table("bronze", "steam_user_events")
    return f"""
WITH r AS (SELECT * FROM {view}),
c AS (SELECT * FROM {catalog} WHERE feature_snapshot_id = '{snapshot}'),
f AS (SELECT * FROM {features} WHERE feature_snapshot_id = '{snapshot}'),
bad_rank AS (SELECT dataset_user_id FROM r GROUP BY dataset_user_id
  HAVING count(*) != count(DISTINCT rank) OR min(rank) != 1
      OR max(rank) != count(*) OR count(*) > 10),
duplicates AS (SELECT dataset_user_id, item_id FROM r
  GROUP BY dataset_user_id, item_id HAVING count(*) > 1)
SELECT
 (SELECT count(*) FROM r) AS rows,
 (SELECT count(DISTINCT dataset_user_id) FROM r) AS users,
 (SELECT count(DISTINCT publication_id) FROM r) AS versions,
 (SELECT min(publication_id) FROM r) AS publication_id,
 (SELECT min(feature_snapshot_id) FROM r) AS feature_snapshot_id,
 (SELECT count(*) FROM r LEFT ANTI JOIN c
  ON r.item_id=c.item_id AND r.steam_appid=c.steam_appid AND r.game_title=c.game_title
     AND r.app_type=c.app_type AND r.store_url=c.store_url) AS invalid_products,
 (SELECT count(*) FROM r WHERE app_type != 'game' OR app_type IS NULL) AS non_games,
 (SELECT count(*) FROM r JOIN f
  ON r.dataset_user_id=f.dataset_user_id AND r.item_id=f.item_id) AS owned,
 (SELECT count(*) FROM bad_rank) AS invalid_rank_users,
 (SELECT count(*) FROM duplicates) AS duplicate_pairs,
 (SELECT count(*) FROM f) AS feature_pairs,
 (SELECT count(*) FROM c) AS catalog_games,
 (SELECT count(*) FROM {raw} WHERE feature_snapshot_id = '{snapshot}') AS bronze_events
""".strip()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--cli", default="databricks")
    parser.add_argument("--profile", default="game-rec")
    args = parser.parse_args(argv)
    state = json.loads(args.state.read_text(encoding="utf-8"))
    pub = state["publication"]
    names = Names(catalog=state["catalog"], environment=state["environment"])
    cli = CLI(args.cli, args.profile, state["host"])
    if "audit_statement_id" not in state:
        warehouses = cli.api("get", "/api/2.0/sql/warehouses").get("warehouses", [])
        if len(warehouses) != 1:
            raise ValueError("Esperado o único SQL warehouse existente no Free Edition")
        response = cli.api(
            "post",
            "/api/2.0/sql/statements",
            {
                "warehouse_id": warehouses[0]["id"],
                "statement": audit_sql(names, pub),
                "wait_timeout": "10s",
                "on_wait_timeout": "CONTINUE",
                "disposition": "INLINE",
            },
        )
        state["audit_statement_id"] = response["statement_id"]
        save_state(args.state, state)
    started = time.monotonic()
    while True:
        response = cli.api("get", "/api/2.0/sql/statements/" + state["audit_statement_id"])
        status = response["status"]["state"]
        if status == "SUCCEEDED":
            break
        if status in {"FAILED", "CANCELED", "CLOSED"}:
            raise RuntimeError(f"Auditoria falhou: {response['status']}")
        if time.monotonic() - started > 600:
            raise TimeoutError("Auditoria ainda ativa: retome com o mesmo arquivo de estado")
        time.sleep(10)
    columns = [c["name"] for c in response["manifest"]["schema"]["columns"]]
    rows = response.get("result", {}).get("data_array", [])
    if len(rows) != 1 or response["manifest"].get("truncated"):
        raise RuntimeError("Auditoria retornou resultado inesperado")
    result = dict(zip(columns, rows[0]))
    expected = {
        "rows": pub["batch_report"]["rows"],
        "users": pub["batch_report"]["users"],
        "versions": 1,
        "publication_id": pub["publication_id"],
        "feature_snapshot_id": pub["feature_snapshot_id"],
        "invalid_products": 0,
        "non_games": 0,
        "owned": 0,
        "invalid_rank_users": 0,
        "duplicate_pairs": 0,
        "feature_pairs": pub["feature_report"]["eligible_pairs"],
        "catalog_games": pub["feature_report"]["eligible_games"],
        "bronze_events": pub["feature_report"]["source_events"],
    }
    for key, value in expected.items():
        if str(result.get(key)) != str(value):
            raise ValueError(f"Auditoria divergiu em {key}: {result.get(key)} != {value}")
    run_id = pub["training_report"]["mlflow_run_id"]
    run = cli.api("get", "/api/2.0/mlflow/runs/get?" + urlencode({"run_id": run_id}))["run"]
    tags = {t["key"]: t["value"] for t in run["data"].get("tags", [])}
    if (
        run["info"]["status"] != "FINISHED"
        or tags.get("published") != "true"
        or tags.get("feature_snapshot_id") != pub["feature_snapshot_id"]
    ):
        raise ValueError("MLflow não confirma a publicação/snapshot esperado")
    artifacts = cli.api(
        "get",
        "/api/2.0/mlflow/artifacts/list?"
        + urlencode(
            {
                "run_id": run_id,
                "path": "pipeline/model",
            }
        ),
    )
    files = {f["path"] for f in artifacts.get("files", [])}
    if (
        not {
            "pipeline/model/" + f
            for f in [
                "model.json",
                "counts.npy",
                "weights.npz",
                "input_contract.json",
                "integrity.json",
            ]
        }
        <= files
    ):
        raise ValueError("Artefatos do modelo incompletos")
    state["storage_audit"] = result
    state["integration_verified"] = True
    save_state(args.state, state)
    print(json.dumps({"integration_verified": True, "storage_audit": result}, indent=2))


if __name__ == "__main__":
    main()
