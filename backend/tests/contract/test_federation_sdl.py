"""Contract tests for Strawberry Federation subgraph SDLs and router config."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from graphql import parse

from tomateto.services.content.federation import export_sdl as export_content_sdl
from tomateto.services.social.federation import export_sdl as export_social_sdl

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
ROUTER_DIR = REPO_ROOT / "infra" / "router"
SUBGRAPHS_DIR = ROUTER_DIR / "subgraphs"
EXPORT_SCRIPT = BACKEND_ROOT / "scripts" / "export_subgraph_sdl.py"


def test_content_federation_sdl_defines_post_entity() -> None:
    """Content subgraph SDL parses cleanly and owns ``Post @key(fields: \"id\")``."""
    sdl = export_content_sdl()
    parse(sdl)
    assert 'type Post @key(fields: "id")' in sdl
    assert "dishName: String!" in sdl
    assert "author: PublicUser!" in sdl
    assert "likeCount" not in sdl
    assert "isLikedByViewer" not in sdl
    assert "isSavedByViewer" not in sdl


def test_social_federation_sdl_extends_post_entity() -> None:
    """Social subgraph SDL parses cleanly and extends ``Post`` with viewer engagement."""
    sdl = export_social_sdl()
    parse(sdl)
    assert 'type Post @key(fields: "id")' in sdl
    assert 'extend type Post @key(fields: "id")' in sdl
    assert "likeCount: Int!" in sdl
    assert "isLikedByViewer: Boolean" in sdl
    assert "isSavedByViewer: Boolean" in sdl


def test_export_script_writes_matching_sdl_files(tmp_path: Path) -> None:
    """``export_subgraph_sdl.py`` writes valid SDLs matching committed ``subgraphs/*.graphql``."""
    spec = importlib.util.spec_from_file_location("export_subgraph_sdl", EXPORT_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    written = module.export_all(output_dir=tmp_path)
    assert set(written.keys()) == {"identity", "content", "social", "notification", "discovery"}
    for name, generated_path in written.items():
        committed_path = SUBGRAPHS_DIR / f"{name}.graphql"
        assert committed_path.is_file(), f"Missing committed SDL: {committed_path}"
        assert generated_path.read_text(encoding="utf-8") == committed_path.read_text(
            encoding="utf-8"
        )


def test_router_and_supergraph_config_files_exist() -> None:
    """Apollo Router and supergraph YAML files declare federation 2.9 and header propagation."""
    router_yaml = (ROUTER_DIR / "router.yaml").read_text(encoding="utf-8")
    supergraph_yaml = (ROUTER_DIR / "supergraph.yaml").read_text(encoding="utf-8")
    content_yaml = (SUBGRAPHS_DIR / "content.yaml").read_text(encoding="utf-8")
    social_yaml = (SUBGRAPHS_DIR / "social.yaml").read_text(encoding="utf-8")

    assert "  path: /graphql\n" in router_yaml
    assert "x-request-id" in router_yaml
    assert "x-principal" in router_yaml
    assert "federation_version: =2.9.3" in supergraph_yaml
    assert "content.graphql" in supergraph_yaml
    assert "social.graphql" in supergraph_yaml
    assert "content.graphql" in content_yaml
    assert "social.graphql" in social_yaml
    for service in ("identity", "content", "social", "notification", "discovery"):
        route = f"routing_url: http://{service}:8000/graphql"
        assert route in supergraph_yaml
        assert f"file: ./subgraphs/{service}.graphql" in supergraph_yaml
        assert route in (SUBGRAPHS_DIR / f"{service}.yaml").read_text(encoding="utf-8")
    notification = (SUBGRAPHS_DIR / "notification.graphql").read_text(encoding="utf-8")
    parse(notification)
    assert "unreadNotificationCount: Int!" in notification
