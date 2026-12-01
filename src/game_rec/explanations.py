"""Decomposição verificável do score item-item; sem inferir gosto ou causalidade."""

import numpy as np
import pandas as pd


def explain_batch(model, features, recommendations, item_names, publication_id, snapshot_id):
    if not features.interaction.eq(1).all():
        raise ValueError("Explicação exige o mesmo contrato binário do modelo")
    if features.duplicated(["user_id", "item_id"]).any():
        raise ValueError("Features duplicadas alterariam a soma de contribuições")
    histories = features.groupby("user_id").item_id.agg(list).to_dict()
    summaries, contributions, max_error = [], [], 0.0
    for user, recs in recommendations.groupby("dataset_user_id", sort=True):
        history = histories.get(user, [])
        if set(history) - model.index.keys():
            raise ValueError("Histórico contém item ausente no modelo final")
        known = sorted({model.index[i] for i in history})
        targets = [model.index[i] for i in recs.item_id]
        if set(known).intersection(targets):
            raise ValueError("Jogo recomendado já está no histórico")
        values = (
            model.weights[known][:, targets].toarray() if known else np.zeros((0, len(targets)))
        )
        for column, rec in enumerate(recs.itertuples()):
            weights = values[:, column].astype(float)
            raw_score = float(weights.sum())
            personalized = rec.reason != "popularity"
            error = abs(raw_score - float(rec.score)) if personalized else 0.0
            if personalized and (
                rec.reason != model.algorithm
                or not np.isclose(raw_score, rec.score, rtol=2e-5, atol=2e-6)
            ):
                raise ValueError(f"Score não reproduzido: user={user}, item={rec.item_id}")
            max_error = max(max_error, error)
            positive = sorted(np.flatnonzero(weights > 0), key=lambda i: (-weights[i], known[i]))[
                :3
            ]
            negative = sorted(np.flatnonzero(weights < 0), key=lambda i: (weights[i], known[i]))[:2]
            shown = positive + negative if personalized else []
            top_names = [item_names[model.items[known[i]]] for i in positive]
            why = (
                "Contribuições positivas do histórico: " + "; ".join(top_names)
                if personalized
                else "Fallback por popularidade na base; sem motivo individual atribuído"
            )
            common = {
                "publication_id": publication_id,
                "feature_snapshot_id": snapshot_id,
                "dataset_user_id": user,
                "item_id": rec.item_id,
            }
            summaries.append(
                {
                    **common,
                    "raw_model_score": raw_score,
                    "positive_sum": float(weights[weights > 0].sum()),
                    "negative_sum": float(weights[weights < 0].sum()),
                    "displayed_contribution_sum": float(weights[shown].sum()),
                    "other_contribution_sum": float(raw_score - weights[shown].sum()),
                    "known_games": len(known),
                    "popularity_users": int(model.counts[targets[column]]),
                    "score_error": error,
                    "explanation": why,
                }
            )
            for position, i in enumerate(shown, 1):
                contributions.append(
                    {
                        **common,
                        "history_item_id": model.items[known[i]],
                        "contribution": float(weights[i]),
                        "direction": "A favor" if weights[i] > 0 else "Contra",
                        "position": position,
                    }
                )
    return (
        pd.DataFrame(summaries),
        pd.DataFrame(contributions),
        {
            "explained_recommendations": len(summaries),
            "contribution_rows": len(contributions),
            "max_score_error": max_error,
            "top_positive": 3,
            "top_negative": 2,
            "meaning": "score decomposition, not causality or evidence of liking a game",
        },
    )
