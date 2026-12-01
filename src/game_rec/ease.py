"""EASE independente: reconstrução linear regularizada de bibliotecas binárias."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import linalg, sparse

MAX_CATALOG_ITEMS = 4500


class EASE:
    algorithm = "ease"
    item_column = "item_id"

    def __init__(self, regularization=100.0):
        if not np.isfinite(regularization) or regularization <= 0:
            raise ValueError("Regularização deve ser positiva e finita")
        self.regularization = float(regularization)

    def fit(self, pairs: pd.DataFrame, *, catalog=None):
        frame = pairs[["user_id", "item_id"]].drop_duplicates()
        if frame.empty or frame.isna().any().any():
            raise ValueError("Treino vazio ou IDs ausentes")
        if not all(isinstance(value, str) and value for value in frame.to_numpy().ravel()):
            raise ValueError("IDs de usuário e jogo devem ser strings não vazias")
        self.items = sorted(set(catalog) if catalog is not None else set(frame.item_id))
        if not 1 <= len(self.items) <= MAX_CATALOG_ITEMS:
            raise ValueError("EASE exige 1..4500 jogos para respeitar o orçamento de memória")
        self.index = {item: i for i, item in enumerate(self.items)}
        if set(frame.item_id) - self.index.keys():
            raise ValueError("Treino contém jogos fora do catálogo")
        users = {user: i for i, user in enumerate(sorted(frame.user_id.unique()))}
        self.n_users = len(users)
        x = sparse.csr_matrix(
            (
                np.ones(len(frame), dtype=np.float64),
                (frame.user_id.map(users), frame.item_id.map(self.index)),
            ),
            shape=(len(users), len(self.items)),
        )
        self.counts = np.asarray(x.sum(axis=0)).ravel().astype(np.float32)
        self.pop_order = np.lexsort((np.arange(len(self.items)), -self.counts))
        gram = (x.T @ x).toarray()
        gram.flat[:: len(self.items) + 1] += self.regularization
        factor = linalg.cho_factor(gram, overwrite_a=True, check_finite=False)
        inverse = linalg.cho_solve(factor, np.eye(len(self.items)), check_finite=False)
        weights = -inverse / np.diag(inverse)[None, :]
        np.fill_diagonal(weights, 0.0)
        self.weights = sparse.csr_matrix(weights.astype(np.float32))
        return self

    def _rank(self, history, k, *, popularity_only=False):
        if not 1 <= k <= 100:
            raise ValueError("k deve estar entre 1 e 100")
        owned = {self.index[item] for item in history if item in self.index}
        scores = np.zeros(len(self.items), dtype=np.float32)
        if owned and not popularity_only:
            scores = np.asarray(self.weights[sorted(owned)].sum(axis=0)).ravel()
        if owned:
            scores[list(owned)] = -np.inf
        positive = np.flatnonzero(scores > 0)
        ranked = positive[np.lexsort((positive, -scores[positive]))].tolist()
        unavailable = set(ranked) | owned
        ranked.extend(int(i) for i in self.pop_order if i not in unavailable)
        return [
            {
                "item_id": self.items[i],
                "rank": rank,
                "score": float(scores[i]) if scores[i] > 0 else 0.0,
                "reason": "ease" if scores[i] > 0 else "popularity",
            }
            for rank, i in enumerate(ranked[:k], 1)
        ]

    def recommend(self, history, k=10):
        """Ranking EASE, com preenchimento determinístico por frequência quando necessário."""
        return self._rank(history, k)

    def recommend_popular(self, history, k=10):
        """Referência estatística de frequência; não ajusta outro modelo."""
        return self._rank(history, k, popularity_only=True)

    def save(self, directory):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        sparse.save_npz(directory / "weights.npz", self.weights)
        np.save(directory / "counts.npy", self.counts, allow_pickle=False)
        metadata = {
            "format_version": 2,
            "algorithm": "ease",
            "regularization": self.regularization,
            "items": self.items,
            "n_users": self.n_users,
        }
        (directory / "model.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, directory):
        """Importa somente EASE; aceita o formato EASE anterior para migração e rollback."""
        directory = Path(directory)
        metadata = json.loads((directory / "model.json").read_text(encoding="utf-8"))
        if metadata.get("algorithm") != "ease" or metadata.get("popularity_only", False):
            raise ValueError("Este projeto carrega somente artefatos EASE")
        artifact_version = metadata.get("format_version")
        if artifact_version == 1:
            contract = json.loads((directory / "input_contract.json").read_text(encoding="utf-8"))
            regularization = contract["params"]["regularization"]
            weights_file = (
                "neighbors.npz"  # Nome físico do artefato histórico, sem algoritmo legado.
            )
        elif artifact_version == 2:
            regularization, weights_file = metadata["regularization"], "weights.npz"
        else:
            raise ValueError("Formato de artefato EASE não suportado")
        model = cls(regularization)
        model.items = metadata["items"]
        model.index = {item: i for i, item in enumerate(model.items)}
        model.n_users = metadata.get("n_users")
        model.counts = np.load(directory / "counts.npy", allow_pickle=False)
        model.weights = sparse.load_npz(directory / weights_file).tocsr()
        n = len(model.items)
        if (
            not 1 <= n <= MAX_CATALOG_ITEMS
            or len(model.index) != n
            or model.weights.shape != (n, n)
            or model.counts.shape != (n,)
            or not np.isfinite(model.weights.data).all()
            or not np.isfinite(model.counts).all()
            or (model.counts < 0).any()
            or np.any(model.weights.diagonal() != 0)
        ):
            raise ValueError("Artefato EASE contém dimensões ou valores inválidos")
        model.pop_order = np.lexsort((np.arange(n), -model.counts))
        return model
