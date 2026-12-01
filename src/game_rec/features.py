"""Pipeline independente de materialização de features, sem treinar modelos."""

import hashlib
import json
import shutil
from pathlib import Path

from game_rec.catalog import read_app_catalog, resolve_catalog
from game_rec.data import file_sha256, interactions, read_events, split_pairs, stable_key


def prepare_features(events_path, apps_path, historical_path, policy_path, output_dir):
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=False)
    events = read_events(events_path)
    pairs = interactions(events)
    apps = read_app_catalog(apps_path, historical_path)
    catalog, items = resolve_catalog(pairs.title, apps, policy_path)
    eligible = catalog[catalog.eligible][["source_title", "item_id"]]
    merged = pairs.merge(eligible, left_on="title", right_on="source_title", validate="m:1")
    features = merged.groupby(["user_id", "item_id"], as_index=False).agg(
        playtime_hours=("hours", "max")
    )
    features["interaction"] = 1.0
    features = split_pairs(features)
    users = events[["user_id"]].drop_duplicates().sort_values("user_id")
    hashes = {
        name: file_sha256(path)
        for name, path in [
            ("events", events_path),
            ("apps", apps_path),
            ("historical", historical_path),
            ("policy", policy_path),
        ]
    }
    code = b"".join(
        (Path(__file__).parent / name).read_bytes()
        for name in ["catalog.py", "data.py", "features.py"]
    )
    hashes["feature_code"] = hashlib.sha256(code).hexdigest()
    snapshot = stable_key(4, "ease-binary-possession-v4", *hashes.values())
    reasons = catalog.exclusion_reason.replace("", "eligible").value_counts().to_dict()
    report = {
        "feature_snapshot_id": snapshot,
        "feature_definition_version": 4,
        "hashes": hashes,
        "source_events": len(events),
        "source_pairs": len(pairs),
        "source_users": len(users),
        "source_titles": int(pairs.title.nunique()),
        "catalog_policy": "confirmed_games_only",
        "catalog_decisions": {k: int(v) for k, v in reasons.items()},
        "eligible_games": len(items),
        "eligible_pairs": len(features),
        "excluded_source_pairs": len(pairs) - len(merged),
        "merged_edition_pairs": len(merged) - len(features),
        "unknown_policy": "quarantine; never become recommendation candidates",
        "feature_used_by_models": "binary interaction; playtime_hours is diagnostic only",
        "identity_semantics": "dataset_user_id; Steam AccountID linkage is not proven by source",
    }
    for frame, name in [
        (features, "user_game_features"),
        (catalog, "catalog_resolution"),
        (items, "game_catalog"),
        (users, "user_registry"),
    ]:
        frame.to_csv(output / f"{name}.csv", index=False)
    shutil.copyfile(policy_path, output / "catalog_policy.csv")
    (output / "feature_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
