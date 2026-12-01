"""Baixa as três fontes públicas fixadas por SHA-256; não aceita alterações silenciosas."""

import argparse
import hashlib
import io
import json
import zipfile
from pathlib import Path
from urllib.request import Request, urlopen

from scripts.databricks_client import ROOT, save_state


def fetch(url, limit=200_000_000):
    with urlopen(
        Request(url, headers={"User-Agent": "ease-recommendation/0.4"}), timeout=90
    ) as response:
        content = response.read(limit + 1)
    if len(content) > limit:
        raise ValueError("Download excede o limite permitido")
    return content


def download(data_dir, lock_path=ROOT / "config/data_sources.lock.json", *, check_only=False):
    lock = json.loads(Path(lock_path).read_text(encoding="utf-8"))
    data_dir = Path(data_dir).resolve()
    written = {}
    for name, source in lock.items():
        target = data_dir / source["path"]
        if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == source["sha256"]:
            written[name] = target
            continue
        if check_only:
            raise ValueError("Fonte ausente ou divergente: " + str(target))
        content = fetch(source["download_url"])
        if source.get("member"):
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                matches = [
                    x for x in archive.infolist() if Path(x.filename).name == source["member"]
                ]
                if len(matches) != 1 or matches[0].file_size > 40_000_000:
                    raise ValueError("Arquivo esperado ausente ou acima do limite no ZIP")
                content = archive.read(matches[0])
        if hashlib.sha256(content).hexdigest() != source["sha256"]:
            raise ValueError("SHA-256 divergiu; revise a fonte antes de atualizar o lock: " + name)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(target.suffix + ".partial")
        temporary.write_bytes(content)
        temporary.replace(target)
        written[name] = target

    def reference(path):
        return path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else str(path)

    manifest = {
        "repository": "https://github.com/Austrum-lab/steam-appdb",
        "commit": lock["apps"]["commit"],
        "path": reference(written["apps"]),
        "sha256": lock["apps"]["sha256"],
        "url": lock["apps"]["download_url"],
        "historical_registry": {
            "path": reference(written["historical"]),
            "sha256": lock["historical"]["sha256"],
            "source": lock["historical"]["source"],
        },
        "events": {"path": reference(written["events"]), "sha256": lock["events"]["sha256"]},
    }
    manifest_path = data_dir / "catalog/manifest.json"
    # O cache já existente também pode ser usado por uma release em execução.
    if not manifest_path.exists():
        save_state(manifest_path, manifest)
    return {"verified_sources": len(written), "manifest": str(manifest_path)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    print(json.dumps(download(args.data_dir, check_only=args.check_only), indent=2))


if __name__ == "__main__":
    main()
