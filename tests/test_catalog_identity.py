import json

import numpy as np
import pandas as pd
import pytest

from game_rec.batch import enrich
from game_rec.catalog import read_app_catalog, resolve_catalog
from game_rec.ease import EASE
from game_rec.features import prepare_features
from game_rec.steam_identity import STEAMID_BASE, owned_appids, parse_steamid64


@pytest.fixture
def registry(tmp_path):
    apps = [
        {"appid": 1, "name": "Base: Game", "type": "game"},
        {"appid": 2, "name": "Base DLC", "type": "dlc"},
        {"appid": 3, "name": "Base Demo", "type": "demo"},
        {"appid": 4, "name": "Base Ultimate Edition", "type": "game"},
        {"appid": 5, "name": "DLC Quest", "type": "game"},
        {"appid": 6, "name": "Base Game", "type": "game"},  # clone novo, fora do histórico
        {"appid": 7, "name": "Collision", "type": "game"},
        {"appid": 8, "name": "Collision", "type": "game"},
        {"appid": 9, "name": "Extra Edition", "type": "game"},
        {"appid": 10, "name": "Base Multiplayer Mod", "type": "game"},
    ]
    app_path = tmp_path / "apps.json"
    app_path.write_text(json.dumps(apps))
    historical = tmp_path / "historical.csv"
    pd.DataFrame([a for a in apps if a["appid"] != 6]).to_csv(historical, index=False)
    policy = tmp_path / "policy.csv"
    policy.write_text(
        "source_title,appid,canonical_appid,canonical_title,decision,reason,evidence_url\n"
        "Base Ultimate Edition,4,1,Base Game,allow,full-game edition,https://example.test/4\n"
    )
    return app_path, historical, policy


def test_catalog_type_identity_and_edition_policy(registry):
    apps, historical, policy = registry
    resolved, items = resolve_catalog(
        [
            "Base Game",
            "Base DLC",
            "Base Demo",
            "Base Ultimate Edition",
            "Unknown",
            "Collision",
            "DLC Quest",
            "Extra Edition",
            "Base Multiplayer Mod",
        ],
        read_app_catalog(apps, historical),
        policy,
    )
    by_title = resolved.set_index("source_title")
    assert by_title.loc["Base Game", "item_id"] == "1"  # nunca o clone recente 6
    assert by_title.loc["Base Ultimate Edition", "item_id"] == "1"
    assert by_title.loc["DLC Quest", "eligible"]  # palavra DLC não basta para excluir um jogo
    assert not by_title.loc[
        ["Base DLC", "Base Demo", "Unknown", "Collision", "Extra Edition", "Base Multiplayer Mod"],
        "eligible",
    ].any()
    assert set(items.item_id) == {"1", "5"}
    assert not items.item_id.duplicated().any()


def test_features_materialize_before_training_and_merge_editions(registry, tmp_path, monkeypatch):
    monkeypatch.setattr(EASE, "fit", lambda *a, **kw: pytest.fail("Features não treinam modelo"))
    apps, historical, policy = registry
    events = tmp_path / "events.csv"
    events.write_text(
        "123,Base Game,purchase,1,0\n123,Base Ultimate Edition,play,4,0\n"
        "123,Base DLC,purchase,1,0\n456,Unknown,purchase,1,0\n"
    )
    report = prepare_features(events, apps, historical, policy, tmp_path / "features")
    frame = pd.read_csv(tmp_path / "features/user_game_features.csv", dtype=str)
    assert len(frame) == 1
    assert frame.item_id.tolist() == ["1"]
    assert report["merged_edition_pairs"] == 1
    assert report["excluded_source_pairs"] == 2
    users = pd.read_csv(tmp_path / "features/user_registry.csv", dtype=str)
    assert set(users.user_id) == {"123", "456"}  # zero histórico continua atendido por fallback


def test_ease_satisfies_regularized_objective_and_roundtrip(tmp_path):
    pairs = pd.DataFrame(
        [("u", "1"), ("u", "2"), ("v", "1"), ("v", "3"), ("w", "2"), ("w", "3")],
        columns=["user_id", "item_id"],
    )
    model = EASE(5).fit(pairs)
    x = np.array([[1, 1, 0], [1, 0, 1], [0, 1, 1]], dtype=float)
    gram = x.T @ x
    b = model.weights.toarray()
    off_diagonal = ~np.eye(3, dtype=bool)
    assert np.allclose(((gram + 5 * np.eye(3)) @ b)[off_diagonal], gram[off_diagonal], atol=1e-6)
    assert np.all(b.diagonal() == 0)
    model.save(tmp_path)
    loaded = EASE.load(tmp_path)
    assert loaded.recommend(["1"], 2) == model.recommend(["1"], 2)
    assert all(r["item_id"] != "1" and r["reason"] == "ease" for r in loaded.recommend(["1"], 2))


def test_output_catalog_gate_rejects_unknown_or_non_game():
    catalog = pd.DataFrame([{"item_id": "1", "game_title": "DLC", "app_type": "dlc"}])
    with pytest.raises(ValueError, match="catálogo"):
        enrich([{"item_id": "1", "rank": 1}], catalog)
    with pytest.raises(ValueError, match="catálogo"):
        enrich([{"item_id": "unknown", "rank": 1}], catalog)


def test_steam_identity_and_private_library():
    steamid = str(STEAMID_BASE + 123)
    identity = parse_steamid64("https://steamcommunity.com/profiles/" + steamid)
    assert identity["accountid32"] == "123"
    assert identity["dataset_link_verified"] is False
    with pytest.raises(ValueError):
        parse_steamid64("https://steamcommunity.com/id/nickname")
    with pytest.raises(ValueError):
        parse_steamid64("123")
    with pytest.raises(ValueError, match="privada"):
        owned_appids({"response": {}})
    assert owned_appids({"response": {"game_count": 1, "games": [{"appid": 10}]}}) == [10]
