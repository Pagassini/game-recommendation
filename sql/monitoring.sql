SELECT publication_id, feature_snapshot_id, count(*) AS recommendations,
       count(DISTINCT dataset_user_id) AS users, count(DISTINCT steam_appid) AS games,
       avg(CASE WHEN reason='popularity' THEN 1.0 ELSE 0.0 END) AS fallback_fraction
FROM workspace.game_recommendation_dev_serving.user_game_recommendations
GROUP BY publication_id, feature_snapshot_id;

-- Deve retornar zero linhas.
SELECT dataset_user_id, count(*) AS n, count(DISTINCT item_id) AS unique_games,
       count(DISTINCT rank) AS unique_ranks, min(rank) AS first_rank, max(rank) AS last_rank
FROM workspace.game_recommendation_dev_serving.user_game_recommendations
GROUP BY dataset_user_id
HAVING n!=unique_games OR n!=unique_ranks OR first_rank!=1 OR last_rank!=n OR n>10;

-- Deve retornar zero: produtos fora do catálogo.
SELECT count(*) AS invalid_products
FROM workspace.game_recommendation_dev_serving.user_game_recommendations r
LEFT ANTI JOIN workspace.game_recommendation_dev_silver.game_catalog c
ON r.feature_snapshot_id=c.feature_snapshot_id AND r.item_id=c.item_id
   AND r.steam_appid=c.steam_appid AND r.game_title=c.game_title
   AND r.app_type=c.app_type AND c.app_type='game';

-- Deve retornar zero: jogos conhecidos em qualquer split.
SELECT count(*) AS owned_recommendations
FROM workspace.game_recommendation_dev_serving.user_game_recommendations r
JOIN workspace.game_recommendation_dev_features.user_game_interaction_features f
ON r.feature_snapshot_id=f.feature_snapshot_id
   AND r.dataset_user_id=f.dataset_user_id AND r.item_id=f.item_id;

-- Quarentena auditável; excluído não significa necessariamente DLC.
SELECT feature_snapshot_id, exclusion_reason, count(*) AS titles
FROM workspace.game_recommendation_dev_silver.steam_title_resolution
WHERE NOT eligible
GROUP BY feature_snapshot_id, exclusion_reason;

-- Apenas um usuário da amostra, não SteamID64.
SELECT steam_appid, game_title, rank, reason, store_url
FROM workspace.game_recommendation_dev_serving.user_game_recommendations
WHERE dataset_user_id='151603712'
ORDER BY rank;

-- Publicação ativa, relógio de ativação e possibilidade de retorno à anterior.
SELECT * FROM workspace.game_recommendation_dev_serving.active_model_publication
WHERE service_name='steam_games';

-- Histórico das releases; indicadores pertencem ao mesmo publication_id do ranking.
SELECT publication_id, feature_snapshot_id, created_at,
       get_json_object(metrics_json,'$.model_algorithm') AS algorithm,
       get_json_object(metrics_json,'$.promotion_decision') AS promotion_decision,
       CAST(get_json_object(metrics_json,'$.fallback_fraction') AS DOUBLE) AS fallback_fraction,
       CAST(get_json_object(metrics_json,'$.catalog_coverage') AS DOUBLE) AS catalog_coverage,
       CAST(get_json_object(metrics_json,'$.excluded_pair_fraction') AS DOUBLE) AS excluded_pair_fraction,
       CAST(get_json_object(metrics_json,'$.max_score_error') AS DOUBLE) AS score_reconstruction_error
FROM workspace.game_recommendation_dev_serving.publication_monitoring_versions
ORDER BY created_at DESC;

-- Zero linhas é obrigatório: recomendações sem explicação na publicação ativa.
SELECT r.publication_id,r.dataset_user_id,r.item_id
FROM workspace.game_recommendation_dev_serving.user_game_recommendations r
LEFT ANTI JOIN workspace.game_recommendation_dev_serving.dashboard_recommendation_explanations x
ON r.publication_id=x.publication_id AND r.dataset_user_id=x.dataset_user_id AND r.item_id=x.item_id;

-- Zero linhas é obrigatório: histórico mostrado e features discordam.
WITH active AS (
  SELECT DISTINCT feature_snapshot_id
  FROM workspace.game_recommendation_dev_serving.user_game_recommendations
)
SELECT f.dataset_user_id,f.item_id
FROM workspace.game_recommendation_dev_features.user_game_interaction_features f
JOIN active a ON f.feature_snapshot_id=a.feature_snapshot_id
LEFT ANTI JOIN workspace.game_recommendation_dev_serving.dashboard_game_library h
ON f.dataset_user_id=h.dataset_user_id AND f.item_id=h.item_id;


