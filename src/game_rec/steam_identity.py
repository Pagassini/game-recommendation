"""SteamID público e biblioteca: sem supor vínculo com IDs do dataset histórico."""

import json
import os
import re
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

STEAMID_BASE = (1 << 56) | (1 << 52) | (1 << 32)


def parse_steamid64(value):
    value = str(value).strip()
    if value.startswith("https://"):
        url = urlparse(value)
        if url.hostname != "steamcommunity.com":
            raise ValueError("Use um SteamID64 ou a URL oficial do perfil")
        match = re.fullmatch(r"/profiles/(\d+)/?", url.path)
        if not match:
            raise ValueError("Resolva a URL /id/ para um perfil /profiles/SteamID64")
        value = match.group(1)
    if not value.isdecimal():
        raise ValueError("SteamID64 deve conter apenas dígitos")
    steamid = int(value)
    account = steamid - STEAMID_BASE
    if not 0 < account < 2**32:
        raise ValueError("Esperado SteamID64 de conta individual pública")
    return {"steamid64": str(steamid), "accountid32": str(account), "dataset_link_verified": False}


def owned_appids(payload):
    response = payload.get("response", payload)
    if "game_count" not in response or "games" not in response:
        raise ValueError("Biblioteca ausente/privada ou incompleta; não assumir lista vazia")
    games = response["games"]
    if response["game_count"] != len(games):
        raise ValueError("Biblioteca truncada: contagem difere dos jogos recebidos")
    ids = [int(game["appid"]) for game in games]
    if any(appid <= 0 for appid in ids) or len(set(ids)) != len(ids):
        raise ValueError("Appids inválidos/duplicados")
    return ids


def fetch_owned_games(steamid64):
    key = os.environ.get("STEAM_WEB_API_KEY")
    if not key:
        raise ValueError("Defina STEAM_WEB_API_KEY localmente; nunca envie a chave no chat")
    identity = parse_steamid64(steamid64)
    query = urlencode(
        {
            "key": key,
            "steamid": identity["steamid64"],
            "include_appinfo": 0,
            "include_played_free_games": 1,
        }
    )
    try:
        request = Request("https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/?" + query)
        with urlopen(request, timeout=30) as response:
            payload = json.loads(response.read(10_000_000))
    except Exception:
        # Exceções HTTP podem carregar a URL com a chave: não propagá-las.
        raise RuntimeError("Falha ao consultar Steam; nenhuma credencial foi registrada") from None
    owned_appids(payload)
    return payload
