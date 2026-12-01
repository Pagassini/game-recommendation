"""Ranking em catálogo completo, sem amostragem de negativos."""

import numpy as np
import pandas as pd

from game_rec.data import stable_key


def histories(pairs: pd.DataFrame) -> dict[str, list[str]]:
    item = "item_id" if "item_id" in pairs else "title"
    return pairs.groupby("user_id")[item].agg(list).to_dict()


def evaluation_users(holdout: pd.DataFrame, limit: int, seed: int) -> list[str]:
    return sorted(holdout.user_id.unique(), key=lambda u: (stable_key(seed, u), u))[:limit]


def evaluate(
    model, known: pd.DataFrame, holdout: pd.DataFrame, users, k: int = 10, *, popularity=False
):
    profiles, targets = histories(known), histories(holdout)
    rows, exposed = [], set()
    probabilities = (model.counts + 1) / (model.counts.sum() + len(model.items))
    for user in users:
        truth = set(targets[user])
        recommend = model.recommend_popular if popularity else model.recommend
        recs = [r["item_id"] for r in recommend(profiles.get(user, []), k)]
        exposed.update(recs)
        hits = np.array([title in truth for title in recs], dtype=float)
        dcg = float(np.sum(hits / np.log2(np.arange(len(recs)) + 2)))
        ideal = float(np.sum(1 / np.log2(np.arange(min(k, len(truth))) + 2)))
        rows.append(
            {
                "user_id": user,
                "recall": float(hits.sum() / len(truth)),
                "history_size": len(profiles.get(user, [])),
                "ndcg": dcg / ideal,
                "hit_rate": float(hits.any()),
                "target_in_catalog": len(truth.intersection(model.index)) / len(truth),
                "target_support": min(
                    (float(model.counts[model.index[t]]) if t in model.index else 0.0)
                    for t in truth
                ),
                "novelty_bits": float(
                    np.mean([-np.log2(probabilities[model.index[t]]) for t in recs])
                )
                if recs
                else 0.0,
            }
        )
    if not rows:
        raise ValueError("Nenhum usuário elegível para avaliação (mínimo: 5 jogos)")
    per_user = pd.DataFrame(rows)
    metrics = {
        f"{name}_at_{k}": float(per_user[name].mean()) for name in ["recall", "ndcg", "hit_rate"]
    }
    metrics.update(
        {
            "catalog_coverage": len(exposed) / len(model.items),
            "target_in_catalog": float(per_user.target_in_catalog.mean()),
            "novelty_bits": float(per_user.novelty_bits.mean()),
            "evaluated_users": len(rows),
        }
    )
    return metrics, per_user


def cohort_metrics(per_user):
    labels = pd.cut(
        per_user.history_size,
        bins=[-1, 5, 20, float("inf")],
        labels=["up_to_5_known_games", "6_to_20", "over_20"],
    )
    return {
        str(label): {
            "users": len(group),
            "ndcg_at_k": float(group.ndcg.mean()),
            "recall_at_k": float(group.recall.mean()),
        }
        for label, group in per_user.groupby(labels, observed=True)
    }


def paired_interval(candidate, baseline, seed: int = 42):
    """IC bootstrap de diferença média de NDCG, pareado por usuário."""
    merged = candidate.merge(baseline, on="user_id", suffixes=("_c", "_b"), validate="1:1")
    if len(merged) != len(candidate) or len(merged) != len(baseline) or merged.empty:
        raise ValueError("Comparação exige exatamente os mesmos usuários")
    diff = (merged.ndcg_c - merged.ndcg_b).to_numpy()
    rng = np.random.default_rng(seed)
    means = [rng.choice(diff, size=len(diff), replace=True).mean() for _ in range(1000)]
    return {
        "ndcg_delta": float(diff.mean()),
        "ndcg_delta_ci_low": float(np.quantile(means, 0.025)),
        "ndcg_delta_ci_high": float(np.quantile(means, 0.975)),
    }
