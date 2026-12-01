"""Configura o dashboard sobre a saída pronta da pipeline; não cria outro Job."""

import argparse
import json
from pathlib import Path

from dashboards.definition import definition
from scripts.databricks_client import CLI, ROOT, save_state, sql


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-state", type=Path, default=ROOT / "outputs/release-state.json")
    parser.add_argument("--state", type=Path, default=ROOT / "outputs/dashboard-state.json")
    parser.add_argument("--cli", default="databricks")
    parser.add_argument("--profile", default="game-rec")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    source = json.loads(args.source_state.read_text(encoding="utf-8"))
    prefix = f"{source['catalog']}.game_recommendation_{source['environment']}_serving."
    dashboard = definition(prefix)
    path = ROOT / "dashboards/game_recommendation.lvdash.json"
    path.write_text(json.dumps(dashboard, indent=2, ensure_ascii=False), encoding="utf-8")
    print("Dashboard revisável: " + str(path), flush=True)
    if not args.apply:
        return
    if not source.get("integration_verified"):
        raise ValueError("Exige publicação do modelo auditada")
    cli = CLI(args.cli, args.profile, source["host"])
    state = json.loads(args.state.read_text(encoding="utf-8")) if args.state.exists() else {}
    warehouses = cli.api("get", "/api/2.0/sql/warehouses").get("warehouses", [])
    if len(warehouses) != 1:
        raise ValueError("Esperado o único SQL warehouse do Free Edition; nenhum é criado")
    warehouse = warehouses[0]["id"]
    state["warehouse_id"] = warehouse
    state["source_publication_id"] = source["publication"]["publication_id"]
    evidence = source["publication"].get("explanation_validation")
    if not evidence:
        raise ValueError("As explicações devem ser produzidas pela pipeline principal")
    state["explanation_validation"] = evidence

    for statement in (ROOT / "dashboards/views.sql").read_text(encoding="utf-8").split(";"):
        if statement.strip():
            sql(
                cli,
                state,
                args.state,
                warehouse,
                statement.strip().replace(
                    "workspace.game_recommendation_dev_",
                    f"{source['catalog']}.game_recommendation_{source['environment']}_",
                ),
                reuse_completed=False,
            )
    checks = {}
    for dataset in dashboard["datasets"]:
        result = sql(
            cli,
            state,
            args.state,
            warehouse,
            "SELECT * FROM ("
            + "".join(dataset["queryLines"])
            + ") "
            + (
                "WHERE dataset_user_id='151603712' LIMIT 20"
                if dataset["name"] != "health"
                else "LIMIT 20"
            ),
            reuse_completed=False,
        )
        checks[dataset["name"]] = result.get("manifest", {}).get("total_row_count", 0)
    state["dataset_checks"] = checks
    save_state(args.state, state)
    if not state.get("dashboard_id"):
        created = cli.api(
            "post",
            "/api/2.0/lakeview/dashboards",
            {
                "display_name": "Jogos — Recomendações e histórico",
                "parent_path": f"/Shared/game-recommendation/{source['environment']}/dashboards",
                "warehouse_id": warehouse,
                "serialized_dashboard": json.dumps(dashboard, ensure_ascii=False),
            },
        )
        state["dashboard_id"] = created["dashboard_id"]
        save_state(args.state, state)
    else:
        current = cli.api("get", "/api/2.0/lakeview/dashboards/" + state["dashboard_id"])
        cli.api(
            "patch",
            "/api/2.0/lakeview/dashboards/" + state["dashboard_id"],
            {
                "etag": current["etag"],
                "serialized_dashboard": json.dumps(dashboard, ensure_ascii=False),
                "warehouse_id": warehouse,
            },
        )
    cli.api(
        "post",
        "/api/2.0/lakeview/dashboards/" + state["dashboard_id"] + "/published",
        {"embed_credentials": False, "warehouse_id": warehouse},
    )
    state["published"] = cli.api(
        "get", "/api/2.0/lakeview/dashboards/" + state["dashboard_id"] + "/published"
    )
    state["url"] = source["host"] + "/dashboardsv3/" + state["dashboard_id"] + "/published"
    save_state(args.state, state)
    print(
        json.dumps({"published": True, "url": state["url"], "dataset_checks": checks}), flush=True
    )


if __name__ == "__main__":
    main()
