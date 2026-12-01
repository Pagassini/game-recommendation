"""Política de promoção congelada antes dos experimentos e comparada ao incumbente."""

from dataclasses import asdict, dataclass

from game_rec.evaluation import cohort_metrics, paired_interval


@dataclass(frozen=True)
class PromotionPolicy:
    min_ndcg_gain: float = 0.005
    max_recall_loss: float = 0.005
    max_cohort_ndcg_loss: float = 0.02
    min_cohort_users: int = 50
    min_relative_coverage: float = 0.90
    max_model_bytes: int = 160_000_000
    max_fit_evaluate_seconds: float = 180.0


def promotion_gate(
    candidate,
    incumbent,
    candidate_rows,
    incumbent_rows,
    resources,
    policy=PromotionPolicy(),
    seed=42,
):
    interval = paired_interval(candidate_rows, incumbent_rows, seed)
    cohorts = cohort_metrics(candidate_rows)
    reference = cohort_metrics(incumbent_rows)
    checks = {
        "minimum_ndcg_gain": interval["ndcg_delta"] >= policy.min_ndcg_gain,
        "positive_confidence_interval": interval["ndcg_delta_ci_low"] > 0,
        "recall_noninferiority": candidate["recall_at_10"]
        >= (incumbent["recall_at_10"] - policy.max_recall_loss),
        "catalog_coverage": candidate["catalog_coverage"]
        >= (incumbent["catalog_coverage"] * policy.min_relative_coverage),
        "model_memory": resources["weight_matrix_bytes"] <= policy.max_model_bytes,
        "runtime": resources["fit_and_evaluate_seconds"] <= policy.max_fit_evaluate_seconds,
    }
    for name, values in reference.items():
        if values["users"] >= policy.min_cohort_users:
            checks["cohort_" + name] = cohorts[name]["ndcg_at_k"] >= (
                values["ndcg_at_k"] - policy.max_cohort_ndcg_loss
            )
    return {
        "approved": all(checks.values()),
        "checks": checks,
        "comparison": interval,
        "policy": asdict(policy),
        "candidate_cohorts": cohorts,
        "incumbent_cohorts": reference,
    }
