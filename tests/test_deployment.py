import json
from pathlib import Path

from game_rec import __version__
from scripts.databricks_client import CLI
from scripts.deploy_databricks import STAGES, plan_deployment, run_and_wait


def test_large_request_uses_file_and_preserves_body(monkeypatch):
    payload = {"serialized_dashboard": "recomendações " * 5000}
    client, captured = CLI("databricks", "test", "https://dbc-example.cloud.databricks.com"), []

    def transport(*args):
        argument = args[args.index("--json") + 1]
        assert argument.startswith("@")
        path = Path(argument[1:])
        captured.append(path)
        assert json.loads(path.read_text(encoding="utf-8")) == payload
        return {"dashboard_id": "ok"}

    monkeypatch.setattr(client, "call", transport)
    assert client.api("patch", "/api/dashboard", payload)["dashboard_id"] == "ok"
    assert not captured[0].exists()


def test_one_stable_job_contains_only_the_four_pipeline_tasks(tmp_path, monkeypatch):
    import scripts.deploy_databricks as deployment

    monkeypatch.setattr(deployment, "ROOT", tmp_path)
    for directory in [
        "data/catalog",
        "data/steam",
        "config",
        "notebooks/pipeline",
        "dist",
        "dashboards",
    ]:
        (tmp_path / directory).mkdir(parents=True)
    for file in [
        "data/catalog/apps.json",
        "data/catalog/historical.csv",
        "data/steam/steam-200k.csv",
        "config/catalog_policy.csv",
        "config/ease.json",
        "dashboards/views.sql",
        f"dist/steam_recommendation-{__version__}-py3-none-any.whl",
    ]:
        (tmp_path / file).write_text("fixture")
    (tmp_path / "data/catalog/manifest.json").write_text(
        json.dumps(
            {
                "path": "data/catalog/apps.json",
                "historical_registry": {"path": "data/catalog/historical.csv"},
            }
        )
    )
    for index, stage in enumerate(STAGES):
        (tmp_path / f"notebooks/pipeline/0{index + 1}_{stage}.py").write_text("# notebook")
    first = plan_deployment("https://dbc-example.cloud.databricks.com")
    assert first["job"]["name"] == "game-recommendation-dev"
    assert [t["task_key"] for t in first["job"]["tasks"]] == STAGES
    assert first["job"]["max_concurrent_runs"] == 1
    assert "schedule" not in first["job"] and "job_clusters" not in first["job"]
    (tmp_path / "config/ease.json").write_text("changed")
    second = plan_deployment("https://dbc-example.cloud.databricks.com")
    assert first["release"] != second["release"]
    assert first["job"]["name"] == second["job"]["name"]
    assert second["job"]["tags"]["model"] == "ease"


def test_resume_does_not_submit_another_run(tmp_path):
    calls = []

    class Completed:
        def api(self, method, endpoint, body=None):
            calls.append((method, endpoint))
            if "get-output" in endpoint:
                return {
                    "notebook_output": {
                        "result": json.dumps(
                            {
                                "published": True,
                                "validation": {"only_confirmed_games": True},
                                "view": "view",
                            }
                        )
                    }
                }
            return {
                "state": {"life_cycle_state": "TERMINATED", "result_state": "SUCCESS"},
                "tasks": [{"task_key": "publish", "run_id": 2}],
            }

    state = {"run_id": 1, "release": "a" * 64}
    run_and_wait(Completed(), state, tmp_path / "state.json")
    assert state["verified"] and all(method == "get" for method, _ in calls)
