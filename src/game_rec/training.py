"""Treinamento exclusivo de EASE, com avaliação e artefato independente do Databricks."""

import json
import platform
import time
from importlib.metadata import version
from pathlib import Path

import numpy as np
import pandas as pd

from game_rec.artifacts import load_model, seal_model
from game_rec.ease import EASE
from game_rec.evaluation import cohort_metrics, evaluate, evaluation_users, paired_interval
from game_rec.quality import PromotionPolicy, promotion_gate


def read_features(directory):
    frame = pd.read_csv(
        Path(directory) / "user_game_features.csv", dtype={"user_id": str, "item_id": str}
    )
    required = {"user_id", "item_id", "playtime_hours", "interaction", "split"}
    if not required <= set(frame) or frame.empty or len(frame) > 250_000:
        raise ValueError("Contrato de colunas/capacidade das features violado")
    hours = pd.to_numeric(frame.playtime_hours, errors="coerce")
    if (
        frame[["user_id", "item_id"]].isna().any().any()
        or frame.user_id.eq("").any()
        or frame.item_id.eq("").any()
        or not np.isfinite(hours).all()
        or hours.lt(0).any()
    ):
        raise ValueError("Features contêm IDs ausentes ou horas inválidas")
    if frame.duplicated(["user_id", "item_id"]).any() or not frame.interaction.eq(1).all():
        raise ValueError("Features devem ser binárias e únicas por usuário/jogo")
    if not frame.split.isin(["train", "validation", "test"]).all():
        raise ValueError("Split inválido")
    return frame


def train_model(feature_dir, output_dir, config, incumbent=None):
    start = time.perf_counter()
    feature_dir, output = Path(feature_dir), Path(output_dir)
    output.mkdir(parents=True, exist_ok=False)
    source = json.loads((feature_dir / "feature_report.json").read_text(encoding="utf-8"))
    frame = read_features(feature_dir)
    catalog = pd.read_csv(feature_dir / "game_catalog.csv", dtype={"item_id": str})
    seed, k = int(config["seed"]), int(config["top_k"])
    regularization = float(config["regularization"])
    if k != 10 or not 1 <= int(config["max_eval_users"]) <= 5000:
        raise ValueError("Este protocolo exige top_k=10 e até 5000 usuários de avaliação")
    incumbent = incumbent or {
        "publication_id": None,
        "algorithm": "ease",
        "params": {"regularization": regularization},
    }
    if incumbent["algorithm"] != "ease":
        raise ValueError("A referência deve ser um modelo EASE")
    require_equivalence = bool(config.get("require_equivalence", False))
    same_parameters = incumbent["params"] == {"regularization": regularization}
    if require_equivalence and (not incumbent.get("publication_id") or not same_parameters):
        raise ValueError("Refatoração equivalente exige referência EASE com os mesmos parâmetros")
    train, val, test = [frame[frame.split.eq(split)] for split in ["train", "validation", "test"]]
    users = evaluation_users(val, int(config["max_eval_users"]), seed)
    from game_rec.data import stable_key

    confirmation = [u for u in users if int(stable_key(seed, "promotion", u), 16) % 5 == 0]
    development = sorted(set(users) - set(confirmation))
    minimum = int(config["min_partition_users"])
    if min(len(development), len(confirmation)) < minimum:
        raise ValueError("Amostra insuficiente nas partições de avaliação")
    before = time.perf_counter()
    model = EASE(regularization).fit(train, catalog=catalog.item_id)
    development_metrics, _ = evaluate(model, train, val, development, k)
    candidate_metrics, candidate_rows = evaluate(model, train, val, confirmation, k)
    baseline_metrics, baseline_rows = evaluate(model, train, val, confirmation, k, popularity=True)
    resources = {
        "fit_and_evaluate_seconds": time.perf_counter() - before,
        "weight_matrix_bytes": int(
            model.weights.data.nbytes + model.weights.indices.nbytes + model.weights.indptr.nbytes
        ),
    }
    policy = PromotionPolicy(**config["promotion_policy"])
    absolute_gate = promotion_gate(
        candidate_metrics, baseline_metrics, candidate_rows, baseline_rows, resources, policy, seed
    )
    if incumbent.get("publication_id"):
        reference = (
            model
            if same_parameters
            else EASE(incumbent["params"]["regularization"]).fit(train, catalog=catalog.item_id)
        )
        reference_metrics, reference_rows = evaluate(reference, train, val, confirmation, k)
        relative_gate = promotion_gate(
            candidate_metrics,
            reference_metrics,
            candidate_rows,
            reference_rows,
            resources,
            policy,
            seed,
        )
        approved_change = relative_gate["approved"]
        chosen_regularization = (
            regularization if approved_change else float(incumbent["params"]["regularization"])
        )
        decision = "promote" if approved_change else "retain_incumbent"
        if require_equivalence:
            decision = "equivalent_refactor"
        if not same_parameters and not approved_change:
            absolute_gate = promotion_gate(
                reference_metrics,
                baseline_metrics,
                reference_rows,
                baseline_rows,
                resources,
                policy,
                seed,
            )
    else:
        relative_gate = absolute_gate
        reference_metrics, reference_rows = baseline_metrics, baseline_rows
        chosen_regularization, decision = regularization, "bootstrap"
    # Não há busca de algoritmos. Todos os números abaixo descrevem apenas EASE ou frequência.
    candidate_rows.to_csv(output / "confirmation_candidate_per_user.csv", index=False)
    reference_rows.to_csv(output / "confirmation_incumbent_per_user.csv", index=False)
    known = frame[~frame.split.eq("test")]
    audit_model = EASE(chosen_regularization).fit(known, catalog=catalog.item_id)
    audit_users = evaluation_users(test, int(config["max_eval_users"]), seed)
    test_metrics, test_rows = evaluate(audit_model, known, test, audit_users, k)
    frequency_metrics, frequency_rows = evaluate(
        audit_model, known, test, audit_users, k, popularity=True
    )
    test_rows.to_csv(output / "test_per_user.csv", index=False)
    frequency_rows.to_csv(output / "baseline_test_per_user.csv", index=False)
    report = {
        "training_protocol": "ease-only-v4",
        "feature_snapshot_id": source["feature_snapshot_id"],
        "feature_report": source,
        "config": config,
        "incumbent": incumbent,
        "algorithm": "ease",
        "params": {"regularization": chosen_regularization},
        "development": development_metrics,
        "confirmation": {
            "candidate": candidate_metrics,
            "incumbent": reference_metrics,
            "frequency_baseline": baseline_metrics,
        },
        "promotion": {**relative_gate, "decision": decision},
        "absolute_quality_gate": absolute_gate,
        "partitions": {
            "development_users": len(development),
            "confirmation_users": len(confirmation),
            "overlap": len(set(development) & set(confirmation)),
        },
        "test": test_metrics,
        "baseline_test": frequency_metrics,
        "comparison": paired_interval(test_rows, frequency_rows, seed),
        "test_cohorts": cohort_metrics(test_rows),
        "publish_allowed": absolute_gate["approved"],
        "require_prediction_equivalence": require_equivalence,
        "resources": resources,
        "evaluation_limitations": "Static library reconstruction. Historical audit data were used "
        "in earlier releases; not a new external test. No future satisfaction claim. "
        "Users with fewer than five games have no targets in this protocol.",
        "environment": {
            "python": platform.python_version(),
            **{name: version(name) for name in ["numpy", "pandas", "scipy"]},
        },
    }
    if report["publish_allowed"]:
        final = EASE(chosen_regularization).fit(frame, catalog=catalog.item_id)
        model_dir = output / "model"
        final.save(model_dir)
        contract = {
            "feature_snapshot_id": source["feature_snapshot_id"],
            "algorithm": "ease",
            "params": report["params"],
            "top_k": k,
            "feature": "binary possession",
            "item_key": "canonical Steam appid",
            "artifact_format": "ease-v2",
        }
        (model_dir / "input_contract.json").write_text(
            json.dumps(contract, indent=2), encoding="utf-8"
        )
        report["artifact_hashes"] = seal_model(model_dir)
        restored = load_model(model_dir, require_integrity=True)
        history = frame[frame.user_id.eq(frame.user_id.iloc[0])].item_id.tolist()
        if restored.recommend(history) != final.recommend(history):
            raise ValueError("Persistência alterou o ranking EASE")
        report["artifact_roundtrip"] = True
    report["elapsed_seconds"] = time.perf_counter() - start
    (output / "training_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
