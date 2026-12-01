import json

import pandas as pd
from scipy import sparse

from game_rec.artifacts import load_model
from game_rec.ease import EASE


def test_previous_ease_artifact_is_imported_without_the_previous_classes(tmp_path):
    pairs = pd.DataFrame(
        [("u", "1"), ("u", "2"), ("v", "1"), ("v", "3")], columns=["user_id", "item_id"]
    )
    original = EASE(100).fit(pairs)
    original.save(tmp_path)
    (tmp_path / "weights.npz").unlink()
    sparse.save_npz(tmp_path / "neighbors.npz", original.weights)
    (tmp_path / "model.json").write_text(
        json.dumps(
            {
                "format_version": 1,
                "algorithm": "ease",
                "items": original.items,
                "item_column": "item_id",
                "popularity_only": False,
            }
        )
    )
    (tmp_path / "input_contract.json").write_text(json.dumps({"params": {"regularization": 100}}))
    migrated = load_model(tmp_path)
    assert isinstance(migrated, EASE)
    assert migrated.recommend(["1"]) == original.recommend(["1"])
