import numpy as np
import pandas as pd
import pytest
from scipy import sparse

from dashboards.explain import explain_batch
from game_rec.ease import EASE


def test_explanations_preserve_negative_weights_and_reconstruct_score():
    model = EASE()
    model.items = ["1", "2", "3", "4"]
    model.index = {x: i for i, x in enumerate(model.items)}
    model.weights = sparse.csr_matrix(
        np.array([[0, 0, 0, 0.8], [0, 0, 0, -0.2], [0, 0, 0, 0.1], [0, 0, 0, 0]], dtype=np.float32)
    )
    model.algorithm, model.counts = "ease", np.array([3, 4, 2, 7])
    features = pd.DataFrame({"user_id": ["u"] * 3, "item_id": ["1", "2", "3"], "interaction": 1.0})
    recs = pd.DataFrame(
        [
            {"dataset_user_id": "u", "item_id": "4", "score": 0.7, "reason": "ease"},
            {"dataset_user_id": "cold", "item_id": "4", "score": 0.0, "reason": "popularity"},
        ]
    )
    summary, terms, evidence = explain_batch(
        model, features, recs, {x: f"Game {x}" for x in model.items}, "123", "snapshot"
    )
    u = summary[summary.dataset_user_id.eq("u")].iloc[0]
    assert u.positive_sum == pytest.approx(0.9)
    assert u.negative_sum == pytest.approx(-0.2)
    assert u.raw_model_score == pytest.approx(0.7)
    assert set(terms.direction) == {"A favor", "Contra"}
    assert terms.dataset_user_id.eq("u").all()
    assert "popularidade" in summary[summary.dataset_user_id.eq("cold")].explanation.iloc[0]
    assert evidence["max_score_error"] < 1e-6
    recs.loc[0, "score"] = 3.0
    with pytest.raises(ValueError, match="Score não reproduzido"):
        explain_batch(model, features, recs, {x: x for x in model.items}, "123", "snapshot")
