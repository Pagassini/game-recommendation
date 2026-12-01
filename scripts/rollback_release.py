"""Valida rollback no Databricks; --apply ativa o destino com proteção de concorrência."""

import argparse
import base64
import hashlib
import json
import time
from pathlib import Path

from game_rec.publication import publication_id
from scripts.databricks_client import CLI, ROOT, save_state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-state", type=Path, default=ROOT / "outputs/release-state.json")
    parser.add_argument("--state", type=Path, default=ROOT / "outputs/rollback-check-state.json")
    parser.add_argument("--target", required=True)
    parser.add_argument("--cli", default="databricks")
    parser.add_argument("--profile", default="game-rec")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    source = json.loads(args.source_state.read_text(encoding="utf-8"))
    expected, target = (
        publication_id(source["publication"]["publication_id"]),
        publication_id(args.target),
    )
    if not source.get("release_audit_verified"):
        raise ValueError("Use uma publicação auditada como origem da operação")
    code = (ROOT / "notebooks/operations/rollback.py").read_bytes()
    params = {
        "catalog": source["catalog"],
        "environment": source["environment"],
        "expected_publication_id": expected,
        "target_publication_id": target,
        "apply": str(args.apply).lower(),
    }
    fingerprint = hashlib.sha256(
        code + json.dumps(params, sort_keys=True).encode() + source["release"].encode()
    ).hexdigest()
    state = json.loads(args.state.read_text(encoding="utf-8")) if args.state.exists() else {}
    if state and state["fingerprint"] != fingerprint:
        raise ValueError("Nova operação exige outro --state para preservar a auditoria")
    cli = CLI(args.cli, args.profile, source["host"])
    if "run_id" not in state:
        folder = f"/Shared/game-recommendation/{source['environment']}/operations"
        remote = folder + "/rollback_" + fingerprint[:16]
        cli.call("workspace", "mkdirs", folder)
        cli.api(
            "post",
            "/api/2.0/workspace/import",
            {
                "path": remote,
                "language": "PYTHON",
                "format": "SOURCE",
                "overwrite": True,
                "content": base64.b64encode(code).decode(),
            },
        )
        submitted = cli.api(
            "post",
            "/api/2.2/jobs/runs/submit",
            {
                "run_name": "game-recommendation-rollback-" + ("apply" if args.apply else "check"),
                "idempotency_token": fingerprint,
                "timeout_seconds": 1200,
                "tasks": [
                    {
                        "task_key": "rollback",
                        "environment_key": "steam_cpu",
                        "timeout_seconds": 1200,
                        "max_retries": 0,
                        "notebook_task": {"notebook_path": remote, "base_parameters": params},
                    }
                ],
                "environments": [
                    {
                        "environment_key": "steam_cpu",
                        "spec": {
                            "environment_version": "4",
                            "dependencies": [
                                source["release_directory"]
                                + "/steam_recommendation-"
                                + source["package_version"]
                                + "-py3-none-any.whl",
                                "mlflow-skinny==3.16.0",
                            ],
                        },
                    }
                ],
            },
        )
        state.update(fingerprint=fingerprint, run_id=submitted["run_id"], parameters=params)
        save_state(args.state, state)
    started, previous = time.monotonic(), None
    while True:
        run = cli.api("get", f"/api/2.2/jobs/runs/get?run_id={state['run_id']}")
        status = run["state"]
        state.update(run_state=status, run_page_url=run.get("run_page_url"))
        save_state(args.state, state)
        if status != previous:
            print(json.dumps({"rollback": status, "run_id": state["run_id"]}), flush=True)
            previous = status
        if status["life_cycle_state"] in {"TERMINATED", "SKIPPED", "INTERNAL_ERROR"}:
            output = cli.api(
                "get", "/api/2.2/jobs/runs/get-output?run_id=" + str(run["tasks"][0]["run_id"])
            )
            state["output"] = output
            save_state(args.state, state)
            if status.get("result_state") != "SUCCESS":
                raise RuntimeError("Operação falhou; consulte o --state, sem novo disparo")
            state["result"] = json.loads(output["notebook_output"]["result"])
            save_state(args.state, state)
            save_state(
                ROOT / "outputs/audit/rollback-validation.json",
                {
                    "run_page_url": state["run_page_url"],
                    "parameters": params,
                    "result": state["result"],
                    "applied": args.apply,
                },
            )
            print(json.dumps(state["result"], indent=2))
            return
        if time.monotonic() - started > 1300:
            raise TimeoutError("Operação ainda ativa; retome com os mesmos argumentos e --state")
        time.sleep(15)


if __name__ == "__main__":
    main()
