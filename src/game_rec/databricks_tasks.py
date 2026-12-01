"""Quatro tarefas independentes, com contratos Delta e snapshots explícitos."""

import json
import re
import shutil
import tempfile
from pathlib import Path

from game_rec.batch import build_batch
from game_rec.data import MAX_ROWS, file_sha256
from game_rec.features import prepare_features
from game_rec.naming import Names
from game_rec.training import train_model

TABLES = {
    "user_game_features": (
        "features",
        "user_game_interaction_features",
        "user_id STRING, item_id STRING, playtime_hours DOUBLE, interaction DOUBLE, split STRING",
    ),
    "catalog_resolution": (
        "silver",
        "steam_title_resolution",
        "source_title STRING, appid LONG, app_type STRING, item_id STRING, "
        "game_title STRING, eligible BOOLEAN, resolution STRING, "
        "exclusion_reason STRING",
    ),
    "game_catalog": (
        "silver",
        "game_catalog",
        "item_id STRING, game_title STRING, steam_appid LONG, app_type STRING, store_url STRING",
    ),
    "user_registry": ("silver", "dataset_users", "user_id STRING"),
}


def context(dbutils):
    for key, default in [
        ("catalog", "workspace"),
        ("environment", "dev"),
        ("release_directory", ""),
        ("execution_id", ""),
        ("feature_snapshot_id", ""),
    ]:
        dbutils.widgets.text(key, default)
    names = Names(
        catalog=dbutils.widgets.get("catalog"), environment=dbutils.widgets.get("environment")
    )
    release = Path(dbutils.widgets.get("release_directory"))
    execution = dbutils.widgets.get("execution_id")
    if not re.fullmatch(r"[0-9]+", execution):
        raise ValueError("execution_id deve ser o job.run_id fornecido pelo Job")
    if not release.resolve().is_relative_to(Path(names.volume).resolve() / "releases"):
        raise ValueError("Release fora do volume deste projeto")
    output = Path(names.volume) / "runs" / execution
    output.mkdir(parents=True, exist_ok=True)
    return names, release, execution, output


def write_snapshot(spark, frame, table, snapshot):
    from pyspark.sql import functions as F

    (
        frame.withColumn("feature_snapshot_id", F.lit(snapshot))
        .write.format("delta")
        .mode("overwrite")
        .option("replaceWhere", f"feature_snapshot_id = '{snapshot}'")
        .saveAsTable(table)
    )
    version = spark.sql(f"DESCRIBE HISTORY {table} LIMIT 1").select("version").collect()[0][0]
    return int(version)


def snapshot_directory(names, snapshot):
    if not re.fullmatch(r"[0-9a-f]{64}", snapshot):
        raise ValueError("Snapshot inválido")
    return Path(names.volume) / "feature_snapshots" / snapshot


def read_snapshot(spark, names, snapshot, local, report_path=None):
    source = snapshot_directory(names, snapshot)
    report_path = report_path or source / "feature_report.json"
    report = json.loads(Path(report_path).read_text())
    if report["feature_snapshot_id"] != snapshot:
        raise ValueError("Manifesto de features incompatível")
    local.mkdir(parents=True, exist_ok=False)
    for key, (layer, entity, _) in TABLES.items():
        table = names.table(layer, entity)
        version = int(report["delta_versions"][key])
        frame = spark.sql(
            f"SELECT * FROM {table} VERSION AS OF {version} "
            f"WHERE feature_snapshot_id = '{snapshot}'"
        ).drop("feature_snapshot_id")
        if "dataset_user_id" in frame.columns:
            frame = frame.withColumnRenamed("dataset_user_id", "user_id")
        data = frame.limit(MAX_ROWS + 1).toPandas()
        if len(data) > MAX_ROWS:
            raise ValueError("Snapshot acima do limite de coleta local")
        data.to_csv(local / f"{key}.csv", index=False)
    shutil.copyfile(report_path, local / "feature_report.json")
    shutil.copyfile(source / "catalog_policy.csv", local / "catalog_policy.csv")
    return report


def prepare_task(spark, dbutils):
    names, release, execution, output = context(dbutils)
    from game_rec.publication import active_id

    current = active_id(spark, names, allow_missing=True)
    if current:
        prior = json.loads((Path(names.volume) / "runs" / current / "publication.json").read_text())
        model = prior["training_report"]
        reference = {
            "publication_id": current,
            "algorithm": model["algorithm"],
            "params": model["params"],
            "feature_snapshot_id": prior["feature_snapshot_id"],
        }
    else:
        config = json.loads((release / "model_config.json").read_text())
        reference = {
            "publication_id": None,
            "algorithm": "ease",
            "params": {"regularization": config["regularization"]},
        }
    (output / "incumbent.json").write_text(json.dumps(reference, indent=2))
    inputs = json.loads((release / "inputs.json").read_text())
    for name, digest in inputs["hashes"].items():
        if file_sha256(release / name) != digest:
            raise ValueError(f"Insumo diverge do hash esperado: {name}")
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp) / "features"
        report = prepare_features(
            release / "steam-200k.csv",
            release / "apps.json",
            release / "historical.csv",
            release / "catalog_policy.csv",
            directory,
        )
        snapshot = report["feature_snapshot_id"]
        target = snapshot_directory(names, snapshot)
        target.mkdir(parents=True, exist_ok=True)
        shutil.copytree(directory, target, dirs_exist_ok=True, copy_function=shutil.copyfile)
        versions = {}
        for key, (layer, entity, schema) in TABLES.items():
            frame = (
                spark.read.schema(schema)
                .option("header", True)
                .option("mode", "FAILFAST")
                .csv(str(target / f"{key}.csv"))
            )
            if "user_id" in frame.columns:
                frame = frame.withColumnRenamed("user_id", "dataset_user_id")
            versions[key] = write_snapshot(spark, frame, names.table(layer, entity), snapshot)
        raw = (
            spark.read.schema(
                "source_user_id STRING, source_title STRING, behavior STRING, "
                "value STRING, unused STRING"
            )
            .option("header", False)
            .csv(str(release / "steam-200k.csv"))
        )
        versions["bronze_events"] = write_snapshot(
            spark, raw, names.table("bronze", "steam_user_events"), snapshot
        )
        apps = (
            spark.read.schema("appid LONG, name STRING, type STRING")
            .option("multiLine", True)
            .json(str(release / "apps.json"))
        )
        write_snapshot(spark, apps, names.table("bronze", "steam_app_metadata"), snapshot)
        report["delta_versions"] = versions
        (target / "feature_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        (output / "feature_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        dbutils.jobs.taskValues.set(key="feature_snapshot_id", value=snapshot)
        dbutils.notebook.exit(json.dumps({"feature_snapshot_id": snapshot, "report": report}))


def train_task(spark, dbutils):
    import mlflow

    names, release, execution, output = context(dbutils)
    snapshot = dbutils.widgets.get("feature_snapshot_id")
    mlflow.set_experiment(f"/Shared/game-recommendation/{names.environment}/ease-training")
    with mlflow.start_run(run_name=f"train-{execution}") as active:
        with tempfile.TemporaryDirectory() as tmp:
            features, training = Path(tmp) / "features", Path(tmp) / "training"
            feature_report = read_snapshot(
                spark, names, snapshot, features, output / "feature_report.json"
            )
            from game_rec.publication import active_id, require_active

            incumbent = json.loads((output / "incumbent.json").read_text())
            if incumbent.get("publication_id"):
                require_active(spark, names, incumbent["publication_id"])
                previous = json.loads(
                    (
                        Path(names.volume)
                        / "runs"
                        / incumbent["publication_id"]
                        / "publication.json"
                    ).read_text()
                )
                if previous["training_report"]["algorithm"] != "ease":
                    raise ValueError("A publicação de referência deve ser EASE")
            elif active_id(spark, names, allow_missing=True) is not None:
                raise ValueError("Já existe publicação: exporte a referência antes de atualizar")
            config = json.loads((release / "model_config.json").read_text())
            report = train_model(features, training, config, incumbent)
            report["mlflow_run_id"] = active.info.run_id
            report["release_directory"] = str(release)
            (training / "training_report.json").write_text(json.dumps(report, indent=2))
            mlflow.log_params(
                {
                    "algorithm": report["algorithm"],
                    **report["params"],
                    "feature_snapshot_id": snapshot,
                    "feature_table": names.table("features", TABLES["user_game_features"][1]),
                    "feature_table_version": feature_report["delta_versions"]["user_game_features"],
                }
            )
            mlflow.set_tags(
                {
                    "feature_snapshot_id": snapshot,
                    "catalog_policy": "confirmed_games_only",
                    "release_id": release.name,
                    "publication_id": execution,
                }
            )
            mlflow.log_metrics({f"test_{k}": v for k, v in report["test"].items()})
            if "promotion" in report:
                mlflow.set_tag("promotion_decision", report["promotion"]["decision"])
                mlflow.log_metrics(
                    {
                        "confirmation_" + key: value
                        for key, value in report["promotion"]["comparison"].items()
                    }
                )
            mlflow.log_dict(report, "training_report.json")
            mlflow.log_artifacts(str(training), artifact_path="pipeline")
            shutil.copytree(training, output / "training", copy_function=shutil.copyfile)
            record = spark.createDataFrame(
                [(execution, snapshot, active.info.run_id, json.dumps(report))],
                "publication_id STRING, feature_snapshot_id STRING, "
                "mlflow_run_id STRING, report_json STRING",
            )
            (
                record.write.format("delta")
                .mode("overwrite")
                .option("replaceWhere", f"publication_id='{execution}'")
                .saveAsTable(names.table("ml", "training_runs"))
            )
            if not report["publish_allowed"]:
                raise RuntimeError("Gate de qualidade reprovou o modelo; publicação preservada")
    dbutils.notebook.exit(json.dumps({"trained": True, "report": report}))


def batch_task(spark, dbutils):
    names, _, execution, output = context(dbutils)
    snapshot = dbutils.widgets.get("feature_snapshot_id")
    with tempfile.TemporaryDirectory() as tmp:
        features, batch = Path(tmp) / "features", Path(tmp) / "batch"
        read_snapshot(spark, names, snapshot, features, output / "feature_report.json")
        report = build_batch(features, output / "training", batch)
        shutil.copytree(batch, output / "batch", copy_function=shutil.copyfile)
        frame = (
            spark.read.schema(
                "item_id STRING, rank INT, score DOUBLE, reason STRING, game_title STRING, "
                "steam_appid LONG, app_type STRING, store_url STRING, user_id STRING"
            )
            .option("header", True)
            .option("mode", "FAILFAST")
            .csv(str(output / "batch/recommendations.csv"))
        )
        from pyspark.sql import functions as F

        frame = (
            frame.withColumnRenamed("user_id", "dataset_user_id")
            .withColumn("publication_id", F.lit(execution))
            .withColumn("feature_snapshot_id", F.lit(snapshot))
        )
        (
            frame.write.format("delta")
            .mode("overwrite")
            .option("replaceWhere", f"publication_id='{execution}'")
            .saveAsTable(names.table("ml", "recommendation_candidates"))
        )
    dbutils.notebook.exit(json.dumps({"batch_created": True, "report": report}))


def publish_task(spark, dbutils):
    from pyspark.sql import functions as F

    names, _, execution, output = context(dbutils)
    snapshot = dbutils.widgets.get("feature_snapshot_id")
    snapshot_directory(names, snapshot)
    report = json.loads((output / "training/training_report.json").read_text())
    feature_report = json.loads((output / "feature_report.json").read_text())
    batch_report = json.loads((output / "batch/batch_report.json").read_text())
    recs = spark.table(names.table("ml", "recommendation_candidates")).filter(
        F.col("publication_id") == execution
    )
    versions_read = feature_report["delta_versions"]
    items = spark.sql(
        f"SELECT * FROM {names.table('silver', 'game_catalog')} "
        f"VERSION AS OF {int(versions_read['game_catalog'])} "
        f"WHERE feature_snapshot_id = '{snapshot}'"
    )
    known = spark.sql(
        f"SELECT dataset_user_id, item_id FROM "
        f"{names.table('features', 'user_game_interaction_features')} "
        f"VERSION AS OF {int(versions_read['user_game_features'])} "
        f"WHERE feature_snapshot_id = '{snapshot}'"
    )
    keys = ["item_id", "steam_appid", "game_title", "app_type", "store_url"]
    invalid_catalog = recs.join(
        items.filter("app_type = 'game'").select(*keys), keys, "left_anti"
    ).count()
    owned = recs.join(known, ["dataset_user_id", "item_id"], "inner").count()
    duplicates = recs.groupBy("dataset_user_id", "item_id").count().filter("count != 1").count()
    ranks = (
        recs.groupBy("dataset_user_id")
        .agg(
            F.count("*").alias("n"),
            F.countDistinct("rank").alias("distinct_ranks"),
            F.min("rank").alias("first"),
            F.max("rank").alias("last"),
        )
        .filter("n != distinct_ranks OR first != 1 OR last != n OR n > 10")
        .count()
    )
    row_count = recs.count()
    validation = {
        "non_game_or_unknown_items": invalid_catalog,
        "owned_recommendations": owned,
        "duplicate_pairs": duplicates,
        "invalid_rank_users": ranks,
        "batch_rows": row_count,
        "only_confirmed_games": invalid_catalog == 0,
    }
    if any([invalid_catalog, owned, duplicates, ranks]) or row_count != batch_report["rows"]:
        raise RuntimeError(f"Publicação bloqueada: {validation}")
    from game_rec.publication import complete_publication

    return complete_publication(
        spark,
        dbutils,
        names,
        execution,
        output,
        report,
        feature_report,
        batch_report,
        validation,
        recs,
    )
