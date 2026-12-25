"""Disposable stack for Sprint C. Never connect fault injection to a developer stack."""

import json
import os
import shutil
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx

ROOT = Path(__file__).resolve().parents[3]
SERVICES = ("identity", "content", "social", "notification", "discovery")
ROUTER_PROBE = """
fn record_forward(request) {
    let rid = request.headers["x-request-id"];
    if rid != () { log_info("sc.router.forward " + rid); }
}
"""


def eventually(check: Callable[[], bool], seconds: float = 15) -> None:
    deadline = time.monotonic() + seconds
    while not check():
        if time.monotonic() >= deadline:
            raise AssertionError(f"Condition not met in {seconds}s: {check}")
        time.sleep(0.15)


class Cluster:
    def __init__(self, folder: Path) -> None:
        docker = shutil.which("docker")
        if not docker:
            raise RuntimeError("Docker is required for -m cluster")
        self.db_password = uuid4().hex
        project = "tmt-sc-" + uuid4().hex[:10]
        self.cmd = [docker, "compose", "-p", project]
        for filename in ("base", *SERVICES, "edge"):
            self.cmd.extend(["-f", str(ROOT / "infra/compose" / f"{filename}.yml")])
        config = json.loads(self.run("config", "--format", "json"))
        # Enable a probe only on this router. Do not log request headers in production.
        script = (ROOT / "infra/router/scripts/errors.rhai").read_text(encoding="utf8")
        probe = script.replace(
            "fn supergraph_service(service) {",
            'fn supergraph_service(service) {\n    service.map_request(Fn("record_forward"));',
        )
        scripts = folder / "scripts"
        scripts.mkdir()
        (scripts / "errors.rhai").write_text(probe + ROUTER_PROBE, encoding="utf8")
        for name, service in config["services"].items():
            if "build" in service:
                del service["build"]
                service["image"] = "tomateto-sc:qa"
                service["environment"]["TOMATETO_TRACE"] = "1"
            if name == "apollo-router":
                for mount in service["volumes"]:
                    if mount["target"] == "/dist/scripts":
                        mount["source"] = scripts.as_posix()
            for port in service.get("ports", []):
                port.pop("published", None)
                port["host_ip"] = "127.0.0.1"
            if "healthcheck" in service:
                service["healthcheck"]["interval"] = "2s"
        path = folder / "stack.json"
        path.write_text(json.dumps(config), encoding="utf8")
        self.cmd = self.cmd[:4] + ["-f", str(path)]

    def run(self, *args: str) -> str:
        # Keep Compose defaults isolated from personal .env, SMTP and AI provider settings.
        env = {
            key: value
            for key, value in os.environ.items()
            if key.upper()
            in {
                "PATH",
                "HOME",
                "USERPROFILE",
                "SYSTEMROOT",
                "LOCALAPPDATA",
                "APPDATA",
                "TEMP",
                "TMP",
                "DOCKER_CONFIG",
                "PROGRAMDATA",
                "PROGRAMFILES",
                "WINDIR",
                "XDG_RUNTIME_DIR",
            }
        }
        env["POSTGRES_PASSWORD"] = self.db_password
        env["COMPOSE_DISABLE_ENV_FILE"] = "1"
        result = subprocess.run(  # noqa: S603
            [*self.cmd, *args],
            env=env,
            cwd=ROOT,
            capture_output=True,
            timeout=180,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if result.returncode:
            raise RuntimeError(result.stderr[-1800:])
        return result.stdout.strip()

    def port(self, service: str, target: int) -> int:
        return int(self.run("port", service, str(target)).rsplit(":", 1)[1])

    def wait_ready(self, service: str) -> None:
        url = f"http://127.0.0.1:{self.port(service,8000)}/health"

        def ready() -> bool:
            try:
                return httpx.get(url, timeout=2, trust_env=False).is_success
            except httpx.HTTPError:
                return False

        eventually(ready, 35)

    @contextmanager
    def stopped(self, name: str) -> Iterator[None]:
        self.run("stop", "-t", "2", name)
        try:
            yield
        finally:
            self.run("start", name)
            if name in SERVICES:
                self.wait_ready(name)


@contextmanager
def disposable_cluster() -> Iterator[Cluster]:
    with TemporaryDirectory(prefix="tmt-sc-") as folder:
        cluster = Cluster(Path(folder))
        try:
            cluster.run("up", "-d", "--wait", "--wait-timeout", "110", "--pull", "never")
            yield cluster
        except Exception:
            print(cluster.run("ps", "-a"))
            raise
        finally:
            cluster.run("down", "-v", "--timeout", "2")
