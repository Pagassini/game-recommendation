"""Resolve ID público via XML do Steam Community, sem login nem chave de API."""

import argparse
import json
import xml.etree.ElementTree as ET
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from game_rec.steam_identity import parse_steamid64


def resolve_public_profile(url):
    parsed = urlparse(url)
    parts = parsed.path.strip("/").split("/")
    if (
        parsed.scheme != "https"
        or parsed.hostname != "steamcommunity.com"
        or len(parts) != 2
        or parts[0] not in {"id", "profiles"}
        or parsed.query
        or parsed.fragment
        or parsed.username
        or parsed.port
    ):
        raise ValueError("Informe apenas a URL HTTPS oficial do perfil Steam")
    request = Request(url.rstrip("/") + "/?xml=1", headers={"User-Agent": "game-rec/0.2"})
    with urlopen(request, timeout=30) as response:
        content = response.read(1_000_001)
    if len(content) > 1_000_000:
        raise ValueError("Perfil acima do limite")
    root = ET.fromstring(content)
    steamid = root.findtext("steamID64")
    if not steamid:
        raise ValueError("Steam não forneceu SteamID64 público nesse perfil")
    return parse_steamid64(steamid)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    args = parser.parse_args()
    print(json.dumps(resolve_public_profile(args.url), indent=2))


if __name__ == "__main__":
    main()
