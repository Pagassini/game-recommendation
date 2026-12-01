"""Exporta e remove definições antigas deste projeto após validar a pipeline única."""

import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlencode

from scripts.databricks_client import CLI, ROOT, save_state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-state", type=Path, required=True)
    parser.add_argument("--backup-dir", type=Path, default=ROOT / "outputs/job-archive")
    parser.add_argument("--cli", default="databricks")
    parser.add_argument("--profile", default="game-rec")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    source = json.loads(args.source_state.read_text(encoding="utf-8"))
    if not source.get("release_audit_verified"):
        raise ValueError("A pipeline única precisa estar executada e auditada")
    keep = source["job_id"]
    cli = CLI(args.cli, args.profile, source["host"])
    jobs = cli.api("get", "/api/2.2/jobs/list?limit=100").get("jobs", [])
    pattern = re.compile(
        r"(game-recommendation-(dashboard|"
        + re.escape(source["environment"])
        + r")|steam-recommendation)-[0-9a-f]{12}$"
    )
    obsolete = [j for j in jobs if j["job_id"] != keep and pattern.fullmatch(j["settings"]["name"])]
    backup = []
    for job in obsolete:
        job_id = job["job_id"]
        if cli.api("get", f"/api/2.2/jobs/runs/list?job_id={job_id}&active_only=true").get("runs"):
            raise ValueError("Há execução ativa em um Job antigo; aguarde antes de consolidar")
        definition = cli.api("get", f"/api/2.2/jobs/get?job_id={job_id}")
        for task in definition["settings"].get("tasks", []):
            path = task.get("notebook_task", {}).get("notebook_path", "")
            if not path.startswith("/Shared/game-recommendation/"):
                raise ValueError("Job não reconhecido como recurso exclusivo deste projeto")
        runs = []
        token = None
        while True:
            query = {"job_id": job_id, "limit": 25}
            if token:
                query["page_token"] = token
            page = cli.api("get", "/api/2.2/jobs/runs/list?" + urlencode(query))
            for run in page.get("runs", []):
                details = cli.api("get", f"/api/2.2/jobs/runs/get?run_id={run['run_id']}")
                outputs = {}
                for task in details.get("tasks", []):
                    if task.get("run_id"):
                        outputs[task["task_key"]] = cli.api(
                            "get", f"/api/2.2/jobs/runs/get-output?run_id={task['run_id']}"
                        )
                runs.append({"run": details, "outputs": outputs})
            token = page.get("next_page_token")
            if not token:
                break
        target = args.backup_dir / f"{job_id}.json"
        save_state(target, {"definition": definition, "runs": runs})
        # Leitura de volta antes de qualquer remoção.
        if json.loads(target.read_text(encoding="utf-8"))["definition"]["job_id"] != job_id:
            raise ValueError("Backup do Job não foi confirmado")
        backup.append({"job_id": job_id, "name": job["settings"]["name"], "runs": len(runs)})
        if args.apply:
            settings = definition["settings"]
            if settings.get("email_notifications") or settings.get("webhook_notifications"):
                cli.api(
                    "post",
                    "/api/2.2/jobs/update",
                    {
                        "job_id": job_id,
                        "new_settings": {"email_notifications": {}, "webhook_notifications": {}},
                    },
                )
            cli.api("post", "/api/2.2/jobs/delete", {"job_id": job_id})
    remaining = cli.api("get", "/api/2.2/jobs/list?limit=100").get("jobs", [])
    name = "game-recommendation-" + source["environment"]
    active = [j for j in remaining if j["settings"]["name"] == name]
    if len(active) != 1 or active[0]["job_id"] != keep:
        raise ValueError("A definição estável da pipeline não foi confirmada")
    result = {
        "kept_job_id": keep,
        "name": name,
        "removed": backup if args.apply else [],
        "exported_jobs": len(backup),
        "applied": args.apply,
    }
    save_state(args.backup_dir / "consolidation.json", result)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
