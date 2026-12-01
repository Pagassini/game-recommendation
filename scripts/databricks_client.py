"""Cliente Databricks e persistência de estado; sem criação implícita de Jobs."""

import hashlib
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def digest_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


class CLI:
    def __init__(self, executable, profile, host):
        self.executable, self.profile, self.host = executable, profile, host

    def call(self, *args):
        # Nunca imprime credenciais nem usa shell=True.
        proc = subprocess.run(
            [self.executable, *args, "--profile", self.profile, "--output", "json"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=180,
            env={**os.environ, "DATABRICKS_HOST": self.host},
        )
        if proc.returncode:
            raise RuntimeError(proc.stderr.strip() or f"CLI falhou: {args[0]}")
        return json.loads(proc.stdout) if proc.stdout.strip() else {}

    def api(self, method, endpoint, body=None):
        args = ["api", method, endpoint]
        if body is not None:
            encoded = json.dumps(body)
            # O dashboard pode exceder o limite da linha de comando do Windows.
            if len(encoded) > 8000:
                with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", suffix=".json", delete=False
                ) as stream:
                    stream.write(encoded)
                    request_path = Path(stream.name)
                try:
                    return self.call(*args, "--json", "@" + str(request_path))
                finally:
                    request_path.unlink(missing_ok=True)
            args += ["--json", encoded]
        return self.call(*args)


def save_state(path, state):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_suffix(".tmp")
    staging.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    staging.replace(path)


def ensure_resource(cli, endpoint, create_body):
    try:
        cli.api("get", endpoint)
    except RuntimeError as error:
        if not any(
            code in str(error)
            for code in (
                "RESOURCE_DOES_NOT_EXIST",
                "SCHEMA_DOES_NOT_EXIST",
                "VOLUME_DOES_NOT_EXIST",
                "does not exist",
                "not found",
            )
        ):
            raise
        cli.api("post", endpoint.rsplit("/", 1)[0], create_body)


def sql(cli, state, state_path, warehouse, statement, *, reuse_completed=True):
    key = hashlib.sha256((state.get("source_publication_id", "") + statement).encode()).hexdigest()
    cache = state.setdefault("statements", {})
    if key in cache and not reuse_completed:
        current = cli.api("get", "/api/2.0/sql/statements/" + cache[key])
        if current["status"]["state"] in {"SUCCEEDED", "FAILED", "CANCELED", "CLOSED"}:
            del cache[key]
    if key not in cache:
        result = cli.api(
            "post",
            "/api/2.0/sql/statements",
            {
                "warehouse_id": warehouse,
                "statement": statement,
                "wait_timeout": "10s",
                "on_wait_timeout": "CONTINUE",
                "disposition": "INLINE",
            },
        )
        cache[key] = result["statement_id"]
        save_state(state_path, state)
    started = time.monotonic()
    while True:
        response = cli.api("get", "/api/2.0/sql/statements/" + cache[key])
        status = response["status"]["state"]
        if status == "SUCCEEDED":
            return response
        if status in {"FAILED", "CANCELED", "CLOSED"}:
            raise RuntimeError(json.dumps(response["status"]))
        if time.monotonic() - started > 600:
            raise TimeoutError("Consulta ainda ativa: retome com o mesmo --state")
        time.sleep(10)
