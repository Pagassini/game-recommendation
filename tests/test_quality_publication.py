from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from game_rec.evaluation import paired_interval
from game_rec.naming import Names
from game_rec.publication import activate
from game_rec.quality import promotion_gate


def gate_rows(values):
    return pd.DataFrame(
        {
            "user_id": [str(i) for i in range(200)],
            "ndcg": values,
            "recall": 0.5,
            "history_size": [30] * 50 + [3] * 150,
        }
    )


def test_gate_uses_incumbent_and_blocks_cohort_regression():
    incumbent = gate_rows(np.full(200, 0.3))
    metrics = {"recall_at_10": 0.5, "catalog_coverage": 0.2}
    resources = {"weight_matrix_bytes": 100, "fit_and_evaluate_seconds": 1.0}
    worse = gate_rows(np.full(200, 0.29))
    result = promotion_gate(metrics, metrics, worse, incumbent, resources)
    assert not result["approved"]
    candidate = gate_rows(np.array([0.26] * 50 + [0.45] * 150))
    result = promotion_gate(metrics, metrics, candidate, incumbent, resources)
    assert result["checks"]["minimum_ndcg_gain"]
    assert result["checks"]["positive_confidence_interval"]
    assert not result["checks"]["cohort_over_20"] and not result["approved"]
    good = gate_rows(np.full(200, 0.4))
    assert promotion_gate(metrics, metrics, good, incumbent, resources)["approved"]
    with pytest.raises(ValueError, match="mesmos usuários"):
        paired_interval(good.iloc[:-1], incumbent)


class FakePointer:
    def __init__(self, value="10", race=False):
        self.value, self.queries, self.race = value, [], race
        self.catalog = SimpleNamespace(tableExists=lambda _: True)

    def sql(self, query):
        self.queries.append(query)
        if query.startswith("UPDATE"):
            self.value = "30" if self.race else "20"
        outer = self

        class Result:
            def collect(self):
                return [[outer.value]]

        return Result()


def test_activation_blocks_stale_release_and_detects_competing_writer():
    stale = FakePointer("30")
    with pytest.raises(RuntimeError, match="mudou"):
        activate(stale, Names(), "10", "20", "a" * 64)
    assert not any(q.startswith("UPDATE") for q in stale.queries)
    dry = FakePointer()
    assert activate(dry, Names(), "10", "20", "a" * 64, dry_run=True)["validated"]
    assert all(q.startswith("SELECT") for q in dry.queries)
    race = FakePointer(race=True)
    with pytest.raises(RuntimeError, match="Publicação mudou"):
        activate(race, Names(), "10", "20", "a" * 64)
    current = FakePointer("20")
    assert activate(current, Names(), "10", "20", "a" * 64)["idempotent"]
