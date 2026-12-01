import json

import pandas as pd

from game_rec.artifacts import load_model
from scripts.smoke import run_smoke


def test_fresh_environment_runs_features_train_and_batch_without_services(tmp_path):
    result = run_smoke(tmp_path / "demo")
    assert result["synthetic"] and result["users"] == 480
    assert result["recommendations"] == 4800 and result["artifact_roundtrip"]
    root = tmp_path / "demo"
    recs = pd.read_csv(root / "batch/recommendations.csv", dtype={"user_id": str, "item_id": str})
    known = pd.read_csv(
        root / "features/user_game_features.csv", dtype={"user_id": str, "item_id": str}
    )
    assert recs.merge(known, on=["user_id", "item_id"]).empty
    assert not recs.duplicated(["user_id", "item_id"]).any()
    model = load_model(root / "training/model", require_integrity=True)
    assert model.algorithm == "ease"
    metadata = json.loads((root / "training/model/model.json").read_text())
    assert set(metadata) == {"format_version", "algorithm", "regularization", "items", "n_users"}
