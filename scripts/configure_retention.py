"""Configura e audita retenção Delta para as versões fixadas pelo projeto."""

import argparse
import json
from pathlib import Path

from game_rec.databricks_tasks import TABLES
from game_rec.naming import Names
from scripts.databricks_client import CLI, ROOT, save_state, sql


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-state", type=Path, default=ROOT / "outputs/release-state.json")
    parser.add_argument("--state", type=Path, default=ROOT / "outputs/retention-state.json")
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--cli", default="databricks")
    parser.add_argument("--profile", default="game-rec")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if not 7 <= args.days <= 365:
        raise ValueError("Retenção permitida: 7..365 dias")
    source = json.loads(args.source_state.read_text(encoding="utf-8"))
    names = Names(catalog=source["catalog"], environment=source["environment"])
    tables = [names.table(layer, entity) for layer, entity, _ in TABLES.values()]
    tables.append(names.table("bronze", "steam_user_events"))
    properties = {
        key: f"interval {args.days} days"
        for key in ["delta.deletedFileRetentionDuration", "delta.logRetentionDuration"]
    }
    plan = {
        "tables": tables,
        "properties": properties,
        "scope": "Delta time travel; not a long-term backup or deletion of logical snapshots",
    }
    save_state(args.state.with_name(args.state.stem + "-plan.json"), plan)
    if not args.apply:
        print(json.dumps(plan, indent=2))
        return
    if not source.get("release_audit_verified"):
        raise ValueError("Configure a retenção a partir de uma publicação auditada")
    cli = CLI(args.cli, args.profile, source["host"])
    warehouses = cli.api("get", "/api/2.0/sql/warehouses")["warehouses"]
    if len(warehouses) != 1:
        raise ValueError("Esperado o warehouse único do Free Edition")
    state = json.loads(args.state.read_text(encoding="utf-8")) if args.state.exists() else {}
    results = {}
    for table in tables:
        assignment = ",".join(f"'{key}'='{value}'" for key, value in properties.items())
        sql(
            cli,
            state,
            args.state,
            warehouses[0]["id"],
            f"ALTER TABLE {table} SET TBLPROPERTIES ({assignment})",
            reuse_completed=False,
        )
        response = sql(
            cli,
            state,
            args.state,
            warehouses[0]["id"],
            f"SHOW TBLPROPERTIES {table}",
            reuse_completed=False,
        )
        values = dict(response["result"]["data_array"])
        actual = {key: values.get(key) for key in properties}
        if actual != properties:
            raise ValueError(f"Retenção não confirmada: {table}: {actual}")
        results[table] = actual
    save_state(
        ROOT / "outputs/audit/retention-validation.json", {**plan, "verified_tables": results}
    )
    print(json.dumps({"retention_days": args.days, "verified_tables": len(results)}))


if __name__ == "__main__":
    main()
