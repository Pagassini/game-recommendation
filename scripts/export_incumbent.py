"""Gera referência revisável para a próxima release a partir da última execução auditada."""

import argparse
import json
from pathlib import Path

from scripts.databricks_client import save_state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-state", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    state = json.loads(args.source_state.read_text(encoding="utf-8"))
    if not state.get("integration_verified"):
        raise ValueError("A referência deve vir de uma publicação auditada")
    pub = state["publication"]
    report = pub["training_report"]
    reference = {
        "publication_id": pub["publication_id"],
        "feature_snapshot_id": pub["feature_snapshot_id"],
        "algorithm": report["algorithm"],
        "params": report["params"],
        "catalog_policy_hash": pub["feature_report"]["hashes"]["policy"],
    }
    save_state(args.output, reference)
    print(json.dumps(reference, indent=2))


if __name__ == "__main__":
    main()
