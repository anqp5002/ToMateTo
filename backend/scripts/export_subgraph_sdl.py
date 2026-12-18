"""Export Strawberry Federation SDL files for all 5 subgraphs.

Usage (from repository root):
    python backend/scripts/export_subgraph_sdl.py
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
SRC_ROOT = BACKEND_ROOT / "src"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "infra" / "router" / "subgraphs"

if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))


def _subgraph_exporters() -> dict[str, Callable[[], str]]:
    from tomateto.services.content.federation import export_sdl as export_content_sdl
    from tomateto.services.discovery.federation import export_sdl as export_discovery_sdl
    from tomateto.services.identity.federation import export_sdl as export_identity_sdl
    from tomateto.services.notification.app import export_sdl as export_notification_sdl
    from tomateto.services.social.federation import export_sdl as export_social_sdl

    return {
        "identity": export_identity_sdl,
        "content": export_content_sdl,
        "notification": export_notification_sdl,
        "social": export_social_sdl,
        "discovery": export_discovery_sdl,
    }


def export_all(output_dir: Path = DEFAULT_OUTPUT_DIR) -> dict[str, Path]:
    """Export all subgraph Federation SDL files into ``output_dir``."""
    output_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}
    for name, exporter in _subgraph_exporters().items():
        target = output_dir / f"{name}.graphql"
        target.write_text(exporter(), encoding="utf-8")
        written[name] = target
    return written


def main() -> int:
    """CLI entrypoint."""
    written = export_all()
    for name, path in written.items():
        print(f"Exported {name} federation SDL -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
