"""Run B-Duy1/B-Duy3 against an isolated Compose project with disposable volumes."""

import os
import secrets
import shutil
import subprocess
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    docker = shutil.which("docker")
    if docker is None:
        raise RuntimeError("Docker is required to check the Discovery container.")
    project = "discovery-check-" + uuid4().hex[:12]
    env = {
        **os.environ,
        "POSTGRES_HOST_PORT": "0",
        "REDIS_HOST_PORT": "0",
        "DISCOVERY_PORT": "0",
        "POSTGRES_DB": "discovery_b_test",
        "POSTGRES_USER": "discovery_test",
        "POSTGRES_PASSWORD": secrets.token_hex(24),
        "DISCOVERY_DB_PASSWORD": secrets.token_hex(24),
        "INTERNAL_PRINCIPAL_KEY": secrets.token_hex(32),
    }

    def compose(*args: str) -> None:
        subprocess.run(  # noqa: S603 - fixed Compose arguments, no shell or user input
            [
                docker,
                "compose",
                "-p",
                project,
                "-f",
                "infra/compose/base.yml",
                "-f",
                "infra/compose/discovery.yml",
                "-f",
                "infra/compose/discovery.check.yml",
                *args,
            ],
            cwd=ROOT,
            env=env,
            check=True,
        )

    try:
        compose("up", "-d", "--build", "--wait", "--wait-timeout", "120", "discovery")
        compose("exec", "-T", "discovery", "python", "backend/tests/benchmarks/discovery_live.py")
    finally:
        # Only this run's randomly named Compose resources belong to the check.
        compose("down", "--volumes")


if __name__ == "__main__":
    main()
