import json

import numpy as np
import pandas as pd
import pytest

from game_rec.artifacts import load_model, seal_model
from game_rec.ease import EASE


def test_regularized_solution_roundtrip_and_ownership(tmp_path):
    pairs = pd.DataFrame(
        [("u", "1"), ("u", "2"), ("v", "1"), ("v", "3"), ("w", "2"), ("w", "3")],
        columns=["user_id", "item_id"],
    )
    model = EASE(5).fit(pairs)
    x = np.array([[1, 1, 0], [1, 0, 1], [0, 1, 1]], dtype=float)
    gram = x.T @ x
    b = model.weights.toarray()
    off = ~np.eye(3, dtype=bool)
    assert np.allclose(((gram + 5 * np.eye(3)) @ b)[off], gram[off], atol=1e-6)
    assert np.all(b.diagonal() == 0)
    assert all(r["item_id"] != "1" for r in model.recommend(["1"]))
    assert model.recommend(["1", "2", "3"]) == []
    model.save(tmp_path)
    (tmp_path / "input_contract.json").write_text("{}")
    seal_model(tmp_path)
    assert load_model(tmp_path, require_integrity=True).recommend(["1"]) == model.recommend(["1"])
    with (tmp_path / "weights.npz").open("ab") as stream:
        stream.write(b"corruption")
    with pytest.raises(ValueError, match="corrompido"):
        load_model(tmp_path, require_integrity=True)


def test_frequency_fallback_and_unseen_catalog_items():
    pairs = pd.DataFrame([("u", "1"), ("v", "1"), ("u", "2")], columns=["user_id", "item_id"])
    model = EASE(100).fit(pairs, catalog=["1", "2", "3"])
    assert model.recommend([])[0]["item_id"] == "1"
    assert all(r["reason"] == "popularity" for r in model.recommend([]))
    assert model.counts[model.index["3"]] == 0
    assert not model.weights[:, model.index["3"]].nnz


def test_loader_rejects_any_other_algorithm(tmp_path):
    (tmp_path / "model.json").write_text(json.dumps({"algorithm": "other", "format_version": 1}))
    with pytest.raises(ValueError, match="somente artefatos EASE"):
        EASE.load(tmp_path)
