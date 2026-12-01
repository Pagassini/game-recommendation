"""Resolução auditável de entidades e política conservadora de jogos elegíveis."""

import json
import re
import unicodedata
from pathlib import Path

import pandas as pd

# Nomes não decidem sozinhos se algo é jogo. Este padrão exige revisão adicional
# de edições/ambientes auxiliares MESMO quando PICS informa type=game.
REVIEW_PATTERN = re.compile(
    r"\b(edition|remaster(?:ed)?|demo|beta|playtest|soundtrack|dedicated server|"
    r"sdk|season pass|content pack|update|test client|test server|deleted scenes|"
    r"multiplayer|mod|redux|hd|remake|anniversary|deluxe|goty|"
    r"director['’]?s cut|benchmark)\b|\btest$",
    re.I,
)


def name_key(value):
    # O CSV histórico omite pontuação e marcas. Normalização determinística,
    # sem retirar palavras/edições ou fuzzy matching; colisões ficam em quarentena.
    value = unicodedata.normalize("NFKC", str(value)).casefold()
    value = re.sub(r"['’™®©]", "", value)
    return " ".join(re.sub(r"[^\w\s]", " ", value).split())


def read_app_catalog(path, historical_path):
    frame = pd.DataFrame(json.loads(Path(path).read_text(encoding="utf-8")))
    if not {"appid", "name", "type"} <= set(frame):
        raise ValueError("Catálogo precisa de appid, name e type")
    frame = frame[["appid", "name", "type"]].copy()
    ids = pd.to_numeric(frame.appid, errors="coerce")
    if ids.isna().any() or ids.le(0).any() or ids.mod(1).ne(0).any():
        raise ValueError("appid inválido no catálogo")
    frame["appid"] = ids.astype("int64")
    if frame.appid.duplicated().any():
        raise ValueError("Catálogo tem IDs duplicados")
    # PICS inclui poucos registros sem nome: não podem resolver título algum.
    frame = frame[frame.name.fillna("").str.strip().ne("")].copy()
    frame["type"] = frame.type.fillna("unknown").str.lower().str.strip()
    frame["key"] = frame.name.map(name_key)
    historical = pd.read_csv(historical_path, usecols=["appid", "name"])
    if historical.appid.duplicated().any():
        raise ValueError("IDs duplicados no catálogo histórico")
    historical["appid"] = historical.appid.astype("int64")
    # Mantém somente IDs existentes no snapshot histórico: nomes atuais isolados
    # não são evidência suficiente para identificar um produto do dataset antigo.
    aliases = historical.assign(key=historical.name.map(name_key))
    frame.attrs["historical_aliases"] = aliases[["appid", "key"]].to_dict("records")
    return frame


def resolve_catalog(titles, apps, policy_path):
    policy = pd.read_csv(policy_path, dtype=str, keep_default_na=False)
    required = {
        "source_title",
        "appid",
        "canonical_appid",
        "canonical_title",
        "decision",
        "reason",
        "evidence_url",
    }
    if not required <= set(policy) or policy.source_title.duplicated().any():
        raise ValueError("Contrato da política inválido ou título duplicado")
    policies = policy.set_index("source_title").to_dict("index")
    by_id = apps.set_index("appid").to_dict("index")
    aliases = pd.DataFrame(apps.attrs.get("historical_aliases", []), columns=["appid", "key"])
    aliases = aliases[aliases.appid.isin(apps.appid)]
    historical_ids = set(aliases.appid)
    names = pd.concat(
        [apps[apps.appid.isin(historical_ids)][["appid", "key"]], aliases]
    ).drop_duplicates()
    by_name = names.groupby("key").appid.agg(list).to_dict()
    rows = []
    for title in sorted(set(titles)):
        rule = policies.get(title)
        candidates = by_name.get(name_key(title), [])
        row = {
            "source_title": title,
            "appid": None,
            "app_type": "unknown",
            "item_id": "",
            "game_title": "",
            "eligible": False,
            "resolution": "unresolved",
            "exclusion_reason": "unmatched_name",
        }
        if rule and rule["decision"] == "reject":
            row.update(resolution="policy", exclusion_reason="policy_reject")
        else:
            if rule:
                if rule["decision"] != "allow" or not rule["reason"] or not rule["evidence_url"]:
                    raise ValueError(f"Regra incompleta: {title}")
                appid = int(rule["appid"])
            elif len(candidates) == 1:
                appid = int(candidates[0])
            else:
                row["exclusion_reason"] = "ambiguous_name" if candidates else "unmatched_name"
                rows.append(row)
                continue
            source = by_id.get(appid)
            if source is None:
                raise ValueError(f"Regra aponta para appid ausente: {appid}")
            row.update(
                appid=appid,
                app_type=source["type"],
                resolution="policy" if rule else "unique_exact_name",
            )
            if source["type"] != "game":
                row["exclusion_reason"] = "non_game_type"
            elif not rule and (
                REVIEW_PATTERN.search(title) or REVIEW_PATTERN.search(source["name"])
            ):
                row["exclusion_reason"] = "edition_or_auxiliary_review_required"
            else:
                canonical = int(rule["canonical_appid"]) if rule else appid
                canonical_app = by_id.get(canonical)
                if canonical_app is None or canonical_app["type"] != "game":
                    raise ValueError(f"Jogo canônico não confirmado: {canonical}")
                row.update(
                    item_id=str(canonical),
                    game_title=rule["canonical_title"] if rule else source["name"],
                    eligible=True,
                    exclusion_reason="",
                )
        rows.append(row)
    resolved = pd.DataFrame(rows)
    resolved["appid"] = resolved.appid.astype("Int64")
    accepted = resolved[resolved.eligible]
    if accepted.empty:
        raise ValueError("Nenhum jogo confirmado pelo catálogo")
    # Um único representante por família/edição. Título curado prevalece.
    names = accepted.groupby("item_id").game_title.agg(lambda x: sorted(set(x)))
    for item_id, values in names.items():
        if len(values) > 1:
            curated = accepted[(accepted.item_id == item_id) & accepted.resolution.eq("policy")]
            name = curated.game_title.iloc[0] if len(curated) else by_id[int(item_id)]["name"]
            resolved.loc[resolved.item_id.eq(item_id), "game_title"] = name
    items = (
        resolved[resolved.eligible][["item_id", "game_title"]]
        .drop_duplicates()
        .sort_values("item_id")
        .reset_index(drop=True)
    )
    items["steam_appid"] = items.item_id.astype("int64")
    items["app_type"] = "game"
    items["store_url"] = "https://store.steampowered.com/app/" + items.item_id + "/"
    return resolved, items


def ownership_items(appids, catalog_rows, policy_path):
    """Mapeia posse real por appid, inclusive edições, para os jogos canônicos."""
    mapping = {
        str(int(row.appid)): row.item_id for row in catalog_rows[catalog_rows.eligible].itertuples()
    }
    policy = pd.read_csv(policy_path, dtype=str, keep_default_na=False)
    mapping.update(
        {r.appid: r.canonical_appid for r in policy.itertuples() if r.decision == "allow"}
    )
    # Appid canônico recebido diretamente também deve ser excluído da recomendação.
    result = {mapping.get(str(int(appid)), str(int(appid))) for appid in appids}
    return sorted(result)
