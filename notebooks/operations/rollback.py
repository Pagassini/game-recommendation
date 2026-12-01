# Databricks notebook source
import json

from game_rec.naming import Names
from game_rec.publication import rollback

for key, default in [
    ("catalog", "workspace"),
    ("environment", "dev"),
    ("expected_publication_id", ""),
    ("target_publication_id", ""),
    ("apply", "false"),
]:
    dbutils.widgets.text(key, default)

mode = dbutils.widgets.get("apply")
if mode not in {"true", "false"}:
    raise ValueError("apply deve ser true ou false")
result = rollback(
    spark,
    Names(catalog=dbutils.widgets.get("catalog"), environment=dbutils.widgets.get("environment")),
    dbutils.widgets.get("expected_publication_id"),
    dbutils.widgets.get("target_publication_id"),
    apply=mode == "true",
)
dbutils.notebook.exit(json.dumps(result))
