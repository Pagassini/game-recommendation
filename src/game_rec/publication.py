"""Release pronta antes da ativação; ponteiro Delta com troca condicional e rollback."""

import json
import re
from pathlib import Path

from game_rec.artifacts import load_model
from game_rec.data import file_sha256
from game_rec.explanations import explain_batch

SERVICE = "steam_games"


def publication_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+", value):
        raise ValueError("Identificador de publicação inválido")
    return value


def active_id(spark, names, *, allow_missing=False):
    if allow_missing and not spark.catalog.tableExists(
        names.table("serving", "user_game_recommendations")
    ):
        return None
    rows = spark.sql(
        "SELECT DISTINCT publication_id FROM "
        + names.table("serving", "user_game_recommendations")
        + " LIMIT 2"
    ).collect()
    if len(rows) != 1:
        raise ValueError("Esperada exatamente uma publicação ativa")
    return publication_id(rows[0][0])


def require_active(spark, names, expected):
    expected = publication_id(expected)
    observed = active_id(spark, names)
    if observed != expected:
        raise RuntimeError(
            f"Publicação mudou: esperado={expected}, atual={observed}; não sobrescrever"
        )
    return observed


def activate(spark, names, expected, target, snapshot, *, dry_run=False):
    """UPDATE condicional protege concorrência entre Jobs de releases diferentes."""
    expected = publication_id(expected) if expected is not None else None
    target = publication_id(target)
    if not re.fullmatch(r"[0-9a-f]{64}", snapshot):
        raise ValueError("Snapshot inválido")
    observed = active_id(spark, names, allow_missing=True)
    if observed == target:
        return {"changed": False, "publication_id": target, "idempotent": True}
    if observed != expected:
        raise RuntimeError("Ponteiro ativo mudou desde a avaliação; ativação bloqueada")
    if dry_run:
        return {"changed": False, "expected": expected, "target": target, "validated": True}
    pointer = names.table("serving", "active_model_publication")
    versions = names.table("serving", "user_game_recommendation_versions")
    spark.sql(f"""CREATE TABLE IF NOT EXISTS {pointer} (
        service_name STRING, publication_id STRING, previous_publication_id STRING,
        feature_snapshot_id STRING, activated_at TIMESTAMP) USING DELTA""")
    expected_sql = "NULL" if expected is None else f"'{expected}'"
    spark.sql(f"""MERGE INTO {pointer} t USING (
        SELECT '{SERVICE}' service_name, {expected_sql} publication_id) s
        ON t.service_name=s.service_name
        WHEN NOT MATCHED THEN INSERT (service_name,publication_id,activated_at)
        VALUES(s.service_name,s.publication_id,current_timestamp())""")
    rows = spark.sql(
        f"SELECT publication_id FROM {pointer} WHERE service_name='{SERVICE}'"
    ).collect()
    if len(rows) != 1 or rows[0][0] != expected:
        raise RuntimeError("Controle de publicação divergiu; não ativar")
    # A view passa a seguir o controle ainda apontando para a publicação anterior.
    spark.sql(
        f"CREATE OR REPLACE VIEW {names.table('serving', 'user_game_recommendations')} AS "
        f"SELECT r.* FROM {versions} r JOIN {pointer} c "
        f"ON r.publication_id=c.publication_id WHERE c.service_name='{SERVICE}'"
    )
    predicate = "publication_id IS NULL" if expected is None else f"publication_id='{expected}'"
    spark.sql(f"""UPDATE {pointer} SET publication_id='{target}',
        previous_publication_id={expected_sql}, feature_snapshot_id='{snapshot}',
        activated_at=current_timestamp()
        WHERE service_name='{SERVICE}' AND {predicate}""")
    require_active(spark, names, target)
    return {"changed": True, "previous_publication_id": expected, "publication_id": target}


def complete_publication(
    spark, dbutils, names, execution, output, report, feature_report, batch_report, validation, recs
):
    import mlflow
    from pyspark.sql import functions as F

    execution = publication_id(execution)
    snapshot = feature_report["feature_snapshot_id"]
    expected = report["incumbent"]["publication_id"]
    if active_id(spark, names, allow_missing=True) not in {expected, execution}:
        raise RuntimeError("Incumbente mudou antes da publicação")
    if not report["publish_allowed"] or not report["artifact_roundtrip"]:
        raise ValueError("Modelo sem aprovação/integridade")
    if report.get("require_prediction_equivalence"):
        prior = json.loads(
            (Path(names.volume) / "runs" / expected / "publication.json").read_text()
        )
        for field in ["events", "apps", "historical", "policy"]:
            if prior["feature_report"]["hashes"][field] != feature_report["hashes"][field]:
                raise ValueError("Refatoração equivalente exige os mesmos dados de origem")
        candidates = names.table("ml", "recommendation_candidates")
        history = names.table("serving", "user_game_recommendation_versions")
        comparison = spark.sql(f"""WITH n AS (SELECT * FROM {candidates}
            WHERE publication_id='{execution}'), o AS (SELECT * FROM {history}
            WHERE publication_id='{expected}')
            SELECT count(*) AS pairs,
              sum(CASE WHEN n.item_id IS NULL OR o.item_id IS NULL OR n.rank!=o.rank
                OR n.reason!=o.reason OR abs(n.score-o.score)>1e-6
                THEN 1 ELSE 0 END) AS differences,
              max(abs(n.score-o.score)) AS max_score_difference
            FROM n FULL OUTER JOIN o ON n.dataset_user_id=o.dataset_user_id AND n.item_id=o.item_id
        """).collect()[0]
        if comparison[0] != batch_report["rows"] or comparison[1] != 0:
            raise ValueError("Refatoração alterou as recomendações publicadas")
        validation["refactor_equivalence"] = {
            "pairs": int(comparison[0]),
            "differences": int(comparison[1]),
            "max_score_difference": float(comparison[2]),
        }
    contract = json.loads((output / "training/model/input_contract.json").read_text())
    if contract["feature_snapshot_id"] != snapshot:
        raise ValueError("Modelo e snapshot incompatíveis")
    model = load_model(output / "training/model", require_integrity=True)
    if report["artifact_hashes"] != json.loads(
        (output / "training/model/integrity.json").read_text()
    ):
        raise ValueError("Hashes divergentes do relatório de treinamento")
    versions_read = feature_report["delta_versions"]
    features = spark.sql(f"""SELECT dataset_user_id AS user_id,item_id,interaction
        FROM {names.table("features", "user_game_interaction_features")}
        VERSION AS OF {int(versions_read["user_game_features"])}
        WHERE feature_snapshot_id='{snapshot}'""").toPandas()
    items = spark.sql(f"""SELECT item_id,game_title
        FROM {names.table("silver", "game_catalog")}
        VERSION AS OF {int(versions_read["game_catalog"])}
        WHERE feature_snapshot_id='{snapshot}'""").toPandas()
    data = recs.select("dataset_user_id", "item_id", "rank", "score", "reason").toPandas()
    summaries, terms, evidence = explain_batch(
        model, features, data, dict(zip(items.item_id, items.game_title)), execution, snapshot
    )
    if evidence["explained_recommendations"] != batch_report["rows"]:
        raise ValueError("Explicações incompletas")
    for frame, entity in [
        (summaries, "dashboard_recommendation_explanations"),
        (terms, "dashboard_recommendation_contributions"),
    ]:
        (
            spark.createDataFrame(frame)
            .write.format("delta")
            .mode("overwrite")
            .option("replaceWhere", f"publication_id='{execution}'")
            .saveAsTable(names.table("serving", entity))
        )
    final = recs.withColumn("mlflow_run_id", F.lit(report["mlflow_run_id"])).withColumn(
        "published_at", F.current_timestamp()
    )
    (
        final.write.format("delta")
        .mode("overwrite")
        .option("replaceWhere", f"publication_id='{execution}'")
        .saveAsTable(names.table("serving", "user_game_recommendation_versions"))
    )
    dashboard_dir = output / "dashboard"
    dashboard_dir.mkdir(exist_ok=True)
    evidence.update(publication_id=execution, feature_snapshot_id=snapshot)
    (dashboard_dir / "explanation_validation.json").write_text(json.dumps(evidence, indent=2))
    metrics = {
        **batch_report,
        "model_algorithm": report["algorithm"],
        "promotion_decision": report["promotion"]["decision"],
        "confirmation_ndcg_delta": report["promotion"]["comparison"]["ndcg_delta"],
        "confirmation_ndcg_ci_low": report["promotion"]["comparison"]["ndcg_delta_ci_low"],
        "max_score_error": evidence["max_score_error"],
        "excluded_pair_fraction": feature_report["excluded_source_pairs"]
        / feature_report["source_pairs"],
    }
    monitoring = spark.createDataFrame(
        [(execution, snapshot, json.dumps(metrics))],
        "publication_id STRING, feature_snapshot_id STRING, metrics_json STRING",
    ).withColumn("created_at", F.current_timestamp())
    (
        monitoring.write.format("delta")
        .mode("overwrite")
        .option("replaceWhere", f"publication_id='{execution}'")
        .saveAsTable(names.table("serving", "publication_monitoring_versions"))
    )
    validation.update(
        explanations_complete=True,
        artifact_integrity=True,
        explanation_rows=evidence["explained_recommendations"],
    )
    release = Path(report["release_directory"])
    for statement in (release / "dashboard_views.sql").read_text(encoding="utf-8").split(";"):
        if statement.strip():
            spark.sql(
                statement.strip().replace(
                    "workspace.game_recommendation_dev_",
                    f"{names.catalog}.game_recommendation_{names.environment}_",
                )
            )
    readiness = {
        "ready": True,
        "publication_id": execution,
        "feature_snapshot_id": snapshot,
        "validation": validation,
        "explanation_validation": evidence,
        "artifact_hashes": report["artifact_hashes"],
        "training_report_sha256": file_sha256(output / "training/training_report.json"),
    }
    (output / "readiness.json").write_text(json.dumps(readiness, indent=2))
    client = mlflow.MlflowClient()
    client.log_dict(report["mlflow_run_id"], validation, "publication_validation.json")
    client.set_tag(report["mlflow_run_id"], "ready", "true")
    activation = activate(spark, names, expected, execution, snapshot)
    result = {
        "published": True,
        "publication_id": execution,
        "view": names.table("serving", "user_game_recommendations"),
        "feature_snapshot_id": snapshot,
        "validation": validation,
        "feature_report": feature_report,
        "training_report": report,
        "batch_report": batch_report,
        "explanation_validation": evidence,
        "activation": activation,
    }
    (output / "publication.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    client.set_tag(report["mlflow_run_id"], "published", "true")
    if (
        spark.table(names.table("serving", "user_game_recommendations")).count()
        != batch_report["rows"]
    ):
        raise RuntimeError("Auditoria após ativação divergiu")
    dbutils.notebook.exit(json.dumps(result))


def rollback(spark, names, expected, target, *, apply=False):
    """Valida ranking, posse e explicações antes de ativar; aceita o destino v2 auditado."""
    target = publication_id(target)
    directory = Path(names.volume) / "runs" / target
    manifest = json.loads((directory / "publication.json").read_text())
    if not manifest["published"] or manifest["publication_id"] != target:
        raise ValueError("Publicação de destino não aprovada")
    evidence = json.loads((directory / "dashboard/explanation_validation.json").read_text())
    snapshot = manifest["feature_snapshot_id"]
    if evidence.get("publication_id") != target or evidence.get("feature_snapshot_id") != snapshot:
        raise ValueError("Explicações de destino incompatíveis")
    load_model(
        directory / "training/model", require_integrity=(directory / "readiness.json").exists()
    )
    versions = manifest["feature_report"]["delta_versions"]
    recommendations = names.table("serving", "user_game_recommendation_versions")
    query = f"""WITH r AS (SELECT * FROM {recommendations}
      WHERE publication_id='{target}'),
    c AS (SELECT * FROM {names.table("silver", "game_catalog")}
      VERSION AS OF {int(versions["game_catalog"])} WHERE feature_snapshot_id='{snapshot}'),
    f AS (SELECT * FROM {names.table("features", "user_game_interaction_features")}
      VERSION AS OF {int(versions["user_game_features"])} WHERE feature_snapshot_id='{snapshot}')
    SELECT (SELECT count(*) FROM r),
      (SELECT count(*) FROM r LEFT ANTI JOIN c ON r.item_id=c.item_id AND r.app_type='game'
       AND r.steam_appid=c.steam_appid AND r.game_title=c.game_title AND r.store_url=c.store_url),
      (SELECT count(*) FROM r JOIN f
       ON r.dataset_user_id=f.dataset_user_id AND r.item_id=f.item_id),
      (SELECT count(*) FROM r LEFT ANTI JOIN
         {names.table("serving", "dashboard_recommendation_explanations")} x
       ON r.publication_id=x.publication_id AND r.dataset_user_id=x.dataset_user_id
         AND r.item_id=x.item_id),
      (SELECT count(*) FROM (SELECT dataset_user_id FROM r GROUP BY dataset_user_id
         HAVING count(*)!=count(DISTINCT item_id) OR count(*)!=count(DISTINCT rank)
           OR min(rank)!=1 OR max(rank)!=count(*) OR count(*)>10))"""
    counts = list(spark.sql(query).collect()[0])
    if counts != [manifest["batch_report"]["rows"], 0, 0, 0, 0]:
        raise ValueError(f"Destino de rollback não passou na auditoria: {counts}")
    return {
        "target_audit": counts,
        **activate(spark, names, expected, target, snapshot, dry_run=not apply),
    }
