"""Integridade SHA-256 e carregamento exclusivo de EASE, sem pickle."""

import json
from pathlib import Path

from game_rec.data import file_sha256
from game_rec.ease import EASE

FILES = ("model.json", "weights.npz", "counts.npy", "input_contract.json")
LEGACY_EASE_FILES = ("model.json", "neighbors.npz", "counts.npy", "input_contract.json")


def seal_model(directory):
    directory = Path(directory)
    hashes = {name: file_sha256(directory / name) for name in FILES}
    (directory / "integrity.json").write_text(json.dumps(hashes, indent=2), encoding="utf-8")
    return hashes


def load_model(directory, *, require_integrity=False):
    directory = Path(directory)
    manifest = directory / "integrity.json"
    if require_integrity or manifest.exists():
        hashes = json.loads(manifest.read_text(encoding="utf-8"))
        if set(hashes) not in [set(FILES), set(LEGACY_EASE_FILES)]:
            raise ValueError("Manifesto de integridade incompleto")
        for name, digest in hashes.items():
            if file_sha256(directory / name) != digest:
                raise ValueError("Artefato corrompido: " + name)
    return EASE.load(directory)
