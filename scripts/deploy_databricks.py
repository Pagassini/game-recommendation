"""Um Job estável por ambiente: features -> EASE -> batch -> publicação."""

import argparse
import base64
import hashlib
import json
import time
from pathlib import Path
from urllib.parse import urlencode

from game_rec import __version__
from game_rec.naming import Names
from scripts.databricks_client import CLI, ROOT, digest_file, ensure_resource, save_state

STAGES = ["prepare_features", "train_evaluate", "batch_recommend", "publish"]


def plan_deployment(
    host,
    catalog="workspace",
    environment="dev",
    manifest_path=None,
    config_path=None,
):
    from urllib.parse import urlparse

    url = urlparse(host)
    if (
        url.scheme != "https"
        or not url.hostname
        or not url.hostname.endswith(".cloud.databricks.com")
        or url.path not in ("", "/")
        or url.username
        or url.query
        or url.fragment
    ):
        raise ValueError("URL HTTPS de workspace AWS Databricks inválida")
    names = Names(catalog=catalog, environment=environment)
    manifest_path = Path(manifest_path or ROOT / "data/catalog/manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    wheel_name = f"steam_recommendation-{__version__}-py3-none-any.whl"
    files = {
        "steam-200k.csv": ROOT / "data/steam/steam-200k.csv",
        "apps.json": ROOT / manifest["path"],
        "historical.csv": ROOT / manifest["historical_registry"]["path"],
        "catalog_policy.csv": ROOT / "config/catalog_policy.csv",
        "source_manifest.json": manifest_path,
        wheel_name: ROOT / "dist" / wheel_name,
    }
    files.update(
        {
            "model_config.json": Path(config_path or ROOT / "config/ease.json"),
            "dashboard_views.sql": ROOT / "dashboards/views.sql",
        }
    )
    hashes = {name: digest_file(path) for name, path in files.items()}
    notebooks = sorted((ROOT / "notebooks/pipeline").glob("*.py"))
    if len(notebooks) != 4:
        raise ValueError("Esperados quatro notebooks de tarefas")
    fingerprint = {
        "files": hashes,
        "notebooks": {p.name: digest_file(p) for p in notebooks},
        "catalog": catalog,
        "environment": environment,
        "runtime": {"environment_version": "4", "mlflow_skinny": "3.16.0"},
    }
    release = hashlib.sha256(json.dumps(fingerprint, sort_keys=True).encode()).hexdigest()
    remote = f"{names.volume}/releases/{release}"
    workspace = f"/Shared/game-recommendation/{environment}/releases/{release}"
    tasks = []
    for i, (key, notebook) in enumerate(zip(STAGES, notebooks)):
        params = {
            "catalog": catalog,
            "environment": environment,
            "release_directory": remote,
            "execution_id": "{{job.run_id}}",
        }
        if i:
            params["feature_snapshot_id"] = "{{tasks.prepare_features.values.feature_snapshot_id}}"
        task = {
            "task_key": key,
            "notebook_task": {
                "notebook_path": f"{workspace}/{notebook.stem}",
                "source": "WORKSPACE",
                "base_parameters": params,
            },
            "environment_key": "steam_cpu",
            "timeout_seconds": 1800,
            "max_retries": 0,
        }
        if i:
            task["depends_on"] = [{"task_key": STAGES[i - 1]}]
        tasks.append(task)
    job = {
        "name": f"game-recommendation-{environment}",
        "max_concurrent_runs": 1,
        "timeout_seconds": 3600,
        "tasks": tasks,
        "tags": {
            "project": "game_recommendation",
            "environment": environment,
            "version": __version__,
            "release": release[:12],
            "model": "ease",
        },
        "environments": [
            {
                "environment_key": "steam_cpu",
                "spec": {
                    "environment_version": "4",
                    "dependencies": [
                        remote + "/" + wheel_name,
                        "mlflow-skinny==3.16.0",
                    ],
                },
            }
        ],
    }
    return {
        "host": host.rstrip("/"),
        "package_version": __version__,
        "catalog": catalog,
        "environment": environment,
        "release": release,
        "release_directory": remote,
        "workspace_directory": workspace,
        "files": {k: str(v) for k, v in files.items()},
        "hashes": hashes,
        "notebooks": [str(p) for p in notebooks],
        "job": job,
    }


def deploy(cli, plan, path, job_id=None):
    state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if state and (state["release"] != plan["release"] or state["host"] != plan["host"]):
        raise ValueError("Use um novo --state para uma release ou workspace diferente")
    cli.call("current-user", "me")
    names = Names(catalog=plan["catalog"], environment=plan["environment"])
    for layer in ["bronze", "silver", "features", "ml", "serving"]:
        schema = names.schema(layer).split(".")[1]
        ensure_resource(
            cli,
            f"/api/2.1/unity-catalog/schemas/{names.schema(layer)}",
            {
                "catalog_name": names.catalog,
                "name": schema,
                "comment": f"Steam game recommendation | {names.environment} | {layer}",
            },
        )
    ml_schema = names.schema("ml").split(".")[1]
    ensure_resource(
        cli,
        f"/api/2.1/unity-catalog/volumes/{names.schema('ml')}.artifacts",
        {
            "catalog_name": names.catalog,
            "schema_name": ml_schema,
            "name": "artifacts",
            "volume_type": "MANAGED",
        },
    )
    cli.call("fs", "mkdir", "dbfs:" + plan["release_directory"])
    for name, local in plan["files"].items():
        cli.call("fs", "cp", local, "dbfs:" + plan["release_directory"] + "/" + name, "--overwrite")
    inputs = path.with_name(path.stem + "-inputs.json")
    save_state(inputs, {"hashes": plan["hashes"], "release": plan["release"]})
    cli.call(
        "fs", "cp", str(inputs), "dbfs:" + plan["release_directory"] + "/inputs.json", "--overwrite"
    )
    cli.call("workspace", "mkdirs", plan["workspace_directory"])
    for local in plan["notebooks"]:
        notebook = Path(local)
        remote_path = plan["workspace_directory"] + "/" + notebook.stem
        try:
            cli.api(
                "post",
                "/api/2.0/workspace/import",
                {
                    "path": remote_path,
                    "format": "SOURCE",
                    "language": "PYTHON",
                    "overwrite": False,
                    "content": base64.b64encode(notebook.read_bytes()).decode(),
                },
            )
        except RuntimeError as error:
            if "RESOURCE_ALREADY_EXISTS" not in str(error) and "already exists" not in str(error):
                raise
            query = urlencode({"path": remote_path, "format": "SOURCE"})
            exported = cli.api("get", f"/api/2.0/workspace/export?{query}")
            remote_text = (
                base64.b64decode(exported["content"]).decode().replace("\r\n", "\n").strip()
            )
            if remote_text != notebook.read_text(encoding="utf-8").strip():
                raise RuntimeError(
                    "Release remota foi editada; não sobrescrever conteúdo divergente"
                )
    if not state:
        state = {
            k: plan[k] for k in ["host", "release", "catalog", "environment", "release_directory"]
        }
        state["package_version"] = plan["package_version"]
        if job_id is None:
            jobs = cli.api("get", "/api/2.2/jobs/list?name=" + plan["job"]["name"]).get("jobs", [])
            matches = [j for j in jobs if j["settings"]["name"] == plan["job"]["name"]]
            if len(matches) > 1:
                raise ValueError("Há Jobs duplicados com o nome estável; revise antes de atualizar")
            job_id = matches[0]["job_id"] if matches else None
        if job_id is not None:
            current = cli.api("get", f"/api/2.2/jobs/get?job_id={job_id}")
            if current["settings"].get("tags", {}).get("project") != "game_recommendation":
                raise ValueError("O Job existente não pertence a este projeto")
            if cli.api("get", f"/api/2.2/jobs/runs/list?job_id={job_id}&active_only=true").get(
                "runs"
            ):
                raise ValueError("Aguarde o Job atual terminar antes de atualizar sua configuração")
            save_state(path.with_name(path.stem + "-job-backup.json"), current)
            cli.api("post", "/api/2.2/jobs/reset", {"job_id": job_id, "new_settings": plan["job"]})
            state["job_id"] = job_id
        else:
            state["job_id"] = cli.api("post", "/api/2.2/jobs/create", plan["job"])["job_id"]
        save_state(path, state)
    return state


def run_and_wait(cli, state, path, timeout=3900):
    if "run_id" not in state:
        state["run_id"] = cli.api(
            "post",
            "/api/2.2/jobs/run-now",
            {
                "job_id": state["job_id"],
                "idempotency_token": state["release"],
            },
        )["run_id"]
        save_state(path, state)
    started, previous = time.monotonic(), None
    while True:
        run = cli.api("get", f"/api/2.2/jobs/runs/get?run_id={state['run_id']}")
        tasks = {
            t["task_key"]: t.get("state", {}).get("life_cycle_state") for t in run.get("tasks", [])
        }
        status = {"run": run.get("state", {}), "tasks": tasks}
        if status != previous:
            print(json.dumps(status), flush=True)
            previous = status
        state.update(
            run_state=run.get("state", {}), run_page_url=run.get("run_page_url"), tasks=tasks
        )
        save_state(path, state)
        if run.get("state", {}).get("life_cycle_state") in {
            "TERMINATED",
            "SKIPPED",
            "INTERNAL_ERROR",
        }:
            outputs = {}
            for task in run.get("tasks", []):
                if task.get("run_id"):
                    outputs[task["task_key"]] = cli.api(
                        "get", f"/api/2.2/jobs/runs/get-output?run_id={task['run_id']}"
                    )
            state["task_outputs"] = outputs
            save_state(path, state)
            if run["state"].get("result_state") != "SUCCESS":
                raise RuntimeError(
                    f"Job falhou; consulte {path}. Nenhum retry automático foi feito"
                )
            evidence = json.loads(outputs["publish"]["notebook_output"]["result"])
            if not evidence.get("published") or not evidence["validation"]["only_confirmed_games"]:
                raise RuntimeError("Contrato de publicação não confirmado")
            state["publication"] = evidence
            state["verified"] = True
            save_state(path, state)
            print(
                json.dumps(
                    {
                        "verified": True,
                        "run_page_url": state["run_page_url"],
                        "view": evidence["view"],
                    }
                ),
                flush=True,
            )
            return state
        if time.monotonic() - started >= timeout:
            raise TimeoutError("Run continua ativo: retome com o mesmo --state; não recrie o Job")
        time.sleep(15)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--catalog", default="workspace")
    parser.add_argument("--environment", default="dev")
    parser.add_argument("--profile", default="game-rec")
    parser.add_argument("--cli", default="databricks")
    parser.add_argument("--state", type=Path, default=ROOT / "outputs/release-state.json")
    parser.add_argument("--config", type=Path, default=ROOT / "config/ease.json")
    parser.add_argument("--job-id", type=int, help="Adota um Job do projeto sem criar outro")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    if args.run and not args.apply:
        parser.error("--run exige --apply")
    plan = plan_deployment(args.host, args.catalog, args.environment, config_path=args.config)
    save_state(args.state.with_name(args.state.stem + "-plan.json"), plan)
    print("Plano salvo em " + str(args.state.with_name(args.state.stem + "-plan.json")), flush=True)
    if args.apply:
        cli = CLI(args.cli, args.profile, plan["host"])
        state = deploy(cli, plan, args.state, args.job_id)
        if args.run:
            run_and_wait(cli, state, args.state)


if __name__ == "__main__":
    main()
