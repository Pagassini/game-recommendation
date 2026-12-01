"""Contrato de entrada, deduplicação e split independente da ordem do arquivo."""

import hashlib
from pathlib import Path

import numpy as np
import pandas as pd

COLUMNS = ["user_id", "title", "behavior", "value", "unused"]
MAX_ROWS = 250_000
MAX_ITEMS = 6_000


def read_events(path: str | Path) -> pd.DataFrame:
    """CSV Steam original: cinco colunas, SEM cabeçalho. Falhar evita treino parcial."""
    raw = pd.read_csv(path, header=None, dtype=str, keep_default_na=False, nrows=MAX_ROWS + 1)
    if raw.shape[1] != 5 or raw.empty or len(raw) > MAX_ROWS:
        raise ValueError("Esperado Steam CSV sem cabeçalho, 5 colunas e 1..250000 linhas")
    raw.columns = COLUMNS
    for name in ["user_id", "title", "behavior"]:
        raw[name] = raw[name].str.strip()
    value = pd.to_numeric(raw.value, errors="coerce")
    invalid = (
        ~raw.user_id.str.fullmatch(r"[0-9]+")
        | raw.title.eq("")
        | ~raw.behavior.isin(["purchase", "play"])
        | ~np.isfinite(value)
        | value.lt(0)
        | (raw.behavior.eq("purchase") & value.ne(1))
    )
    if invalid.any():
        raise ValueError(f"Contrato violado: {int(invalid.sum())} linhas inválidas")
    raw["value"] = value.astype(float)
    if raw.title.nunique() > MAX_ITEMS:
        raise ValueError("Limite de 6000 jogos excedido; revise capacidade antes de ampliar")
    return raw


def interactions(events: pd.DataFrame) -> pd.DataFrame:
    """Um par por usuário/jogo. Play implica posse; horas são apenas diagnóstico.

    Compra e play do mesmo par nunca vão para partições distintas. Não somamos
    snapshots/duplicatas de horas, e não usamos horas como nota de preferência.
    """
    frame = events.assign(hours=np.where(events.behavior.eq("play"), events.value, 0.0))
    return (
        frame.groupby(["user_id", "title"], as_index=False)
        .agg(hours=("hours", "max"))
        .sort_values(["user_id", "title"])
        .reset_index(drop=True)
    )


def stable_key(seed: int, *parts: str) -> str:
    import json

    return hashlib.sha256(json.dumps([seed, *parts], ensure_ascii=False).encode()).hexdigest()


def split_pairs(pairs: pd.DataFrame, seed: int = 42) -> pd.DataFrame:
    """Usuários com >=5 jogos: um teste, um validação, demais treino.

    Demais usuários ficam integralmente no treino. Sem filtro por popularidade
    global: jogos frios permanecem no denominador da avaliação.
    """
    result = pairs.copy()
    item = "item_id" if "item_id" in result else "title"
    result["_hash"] = [stable_key(seed, u, t) for u, t in zip(result.user_id, result[item])]
    result = result.sort_values(["user_id", "_hash", item])
    rank = result.groupby("user_id").cumcount()
    eligible = result.groupby("user_id")[item].transform("size").ge(5)
    result["split"] = np.select(
        [eligible & rank.eq(0), eligible & rank.eq(1)], ["test", "validation"], "train"
    )
    return result.drop(columns="_hash").sort_values(["user_id", item]).reset_index(drop=True)


def file_sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()
