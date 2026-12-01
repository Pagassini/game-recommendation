CREATE OR REPLACE VIEW workspace.game_recommendation_dev_serving.dashboard_game_library AS
WITH active AS (
  SELECT DISTINCT publication_id, feature_snapshot_id
  FROM workspace.game_recommendation_dev_serving.user_game_recommendations
)
SELECT a.publication_id, a.feature_snapshot_id, trim(e.source_user_id) AS dataset_user_id,
       m.item_id, m.game_title,
       MAX(CASE WHEN trim(e.behavior)='purchase' THEN 1 ELSE 0 END) AS purchased,
       MAX(CASE WHEN trim(e.behavior)='play' THEN 1 ELSE 0 END) AS played,
       MAX(CASE WHEN trim(e.behavior)='play' THEN CAST(e.value AS DOUBLE) ELSE 0 END) AS hours,
       concat_ws(' | ', sort_array(collect_set(e.source_title))) AS source_titles
FROM active a
JOIN workspace.game_recommendation_dev_bronze.steam_user_events e
  ON e.feature_snapshot_id=a.feature_snapshot_id
JOIN workspace.game_recommendation_dev_silver.steam_title_resolution m
  ON m.feature_snapshot_id=a.feature_snapshot_id AND m.source_title=trim(e.source_title) AND m.eligible
GROUP BY a.publication_id,a.feature_snapshot_id,trim(e.source_user_id),m.item_id,m.game_title;

CREATE OR REPLACE VIEW workspace.game_recommendation_dev_serving.dashboard_ignored_library AS
WITH active AS (
  SELECT DISTINCT publication_id, feature_snapshot_id
  FROM workspace.game_recommendation_dev_serving.user_game_recommendations
)
SELECT a.publication_id, trim(e.source_user_id) AS dataset_user_id, e.source_title,
       m.app_type, m.exclusion_reason,
       MAX(CASE WHEN trim(e.behavior)='purchase' THEN 1 ELSE 0 END) AS purchased,
       MAX(CASE WHEN trim(e.behavior)='play' THEN 1 ELSE 0 END) AS played,
       MAX(CASE WHEN trim(e.behavior)='play' THEN CAST(e.value AS DOUBLE) ELSE 0 END) AS hours
FROM active a
JOIN workspace.game_recommendation_dev_bronze.steam_user_events e
  ON e.feature_snapshot_id=a.feature_snapshot_id
JOIN workspace.game_recommendation_dev_silver.steam_title_resolution m
  ON m.feature_snapshot_id=a.feature_snapshot_id AND m.source_title=trim(e.source_title)
     AND NOT m.eligible
GROUP BY a.publication_id,trim(e.source_user_id),e.source_title,m.app_type,m.exclusion_reason;

CREATE OR REPLACE VIEW workspace.game_recommendation_dev_serving.dashboard_recommendations AS
SELECT r.*,
       CASE WHEN r.reason='popularity' THEN 'Popularidade'
            ELSE 'EASE — personalizado' END AS method,
       coalesce(x.explanation,'Explicação não materializada para esta publicação') AS explanation,
       x.raw_model_score, x.positive_sum, x.negative_sum, x.other_contribution_sum,
       x.known_games, x.popularity_users, x.score_error
FROM workspace.game_recommendation_dev_serving.user_game_recommendations r
LEFT JOIN workspace.game_recommendation_dev_serving.dashboard_recommendation_explanations x
ON r.publication_id=x.publication_id AND r.dataset_user_id=x.dataset_user_id AND r.item_id=x.item_id;

CREATE OR REPLACE VIEW workspace.game_recommendation_dev_serving.dashboard_contributions AS
SELECT r.dataset_user_id, r.rank, r.item_id, r.game_title AS recommended_game,
       h.game_title AS history_game, c.direction, c.contribution, c.position,
       CASE WHEN h.purchased=1 THEN 'Sim' ELSE 'Não' END AS purchased,
       CASE WHEN h.played=1 THEN 'Sim' ELSE 'Não' END AS played, h.hours
FROM workspace.game_recommendation_dev_serving.user_game_recommendations r
JOIN workspace.game_recommendation_dev_serving.dashboard_recommendation_contributions c
  ON r.publication_id=c.publication_id AND r.dataset_user_id=c.dataset_user_id AND r.item_id=c.item_id
JOIN workspace.game_recommendation_dev_serving.dashboard_game_library h
  ON r.publication_id=h.publication_id AND r.dataset_user_id=h.dataset_user_id
     AND c.history_item_id=h.item_id;

CREATE OR REPLACE VIEW workspace.game_recommendation_dev_serving.dashboard_user_summary AS
WITH users AS (
  SELECT DISTINCT dataset_user_id FROM workspace.game_recommendation_dev_serving.user_game_recommendations
), lib AS (
  SELECT dataset_user_id, count(*) AS eligible_games, sum(purchased) AS purchased_games,
         sum(played) AS played_games, sum(hours) AS hours,
         sum(CASE WHEN purchased=1 AND played=0 THEN 1 ELSE 0 END) AS purchase_only
  FROM workspace.game_recommendation_dev_serving.dashboard_game_library GROUP BY dataset_user_id
), ignored AS (
  SELECT dataset_user_id,count(*) AS ignored_items
  FROM workspace.game_recommendation_dev_serving.dashboard_ignored_library GROUP BY dataset_user_id
)
SELECT u.dataset_user_id,coalesce(l.eligible_games,0) AS eligible_games,
       coalesce(l.purchased_games,0) AS purchased_games,coalesce(l.played_games,0) AS played_games,
       coalesce(l.purchase_only,0) AS purchase_only,coalesce(l.hours,0.0) AS hours,
       coalesce(i.ignored_items,0) AS ignored_items
FROM users u LEFT JOIN lib l USING(dataset_user_id) LEFT JOIN ignored i USING(dataset_user_id);
