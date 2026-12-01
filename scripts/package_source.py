"""Empacota somente código, configuração e documentação para outra máquina."""

import argparse
import hashlib
import json
import zipfile
from pathlib import Path

from game_rec import __version__

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = (
    "src/game_rec/*.py",
    "scripts/*.py",
    "scripts/*.ps1",
    "tests/*.py",
    "notebooks/**/*.py",
    "config/*.json",
    "config/*.csv",
    "dashboards/*.py",
    "dashboards/*.sql",
    "dashboards/*.json",
    "sql/*.sql",
    "docs/*.md",
    "docs/*.pdf",
    "docs/figures/*.png",
    "docs/figures/*.svg",
    "docs/evidence/metrics.json",
    "docs/evidence/portable-run.json",
    "docs/evidence/refactor-result.json",
    ".github/workflows/*.yml",
    "README.md",
    "pyproject.toml",
    ".gitignore",
)


def source_files(root=ROOT):
    """Uma lista permitida evita exportar estados, dados e ambientes locais."""
    return sorted({p for pattern in PATTERNS for p in root.glob(pattern) if p.is_file()})


def package(output):
    files = source_files()
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, path.relative_to(ROOT).as_posix())
    # Lê e verifica o ZIP antes de informar sucesso.
    with zipfile.ZipFile(output) as archive:
        if archive.testzip() is not None or len(archive.namelist()) != len(files):
            raise ValueError("Falha na verificação do pacote fonte")
    return {
        "version": __version__,
        "files": len(files),
        "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
        "archive": str(output.resolve()),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=ROOT / f"output/source/game-recommendation-{__version__}.zip"
    )
    args = parser.parse_args()
    print(json.dumps(package(args.output), indent=2))


if __name__ == "__main__":
    main()
