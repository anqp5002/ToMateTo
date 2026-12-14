"""Verify package imports in clean interpreter processes."""

import importlib
import multiprocessing

import pytest


def _check_package(package: str, classes: dict[str, str]) -> None:
    module = importlib.import_module(package)
    from tomateto.domain.base import Base

    for class_name, table_name in classes.items():
        entity = getattr(module, class_name)
        assert entity.__table__ is Base.metadata.tables[table_name]


@pytest.mark.parametrize(
    ("package", "classes"),
    [
        (
            "tomateto.services.discovery.domain.assistant",
            {"ChatSession": "chat_sessions", "ChatMessage": "chat_messages"},
        ),
        (
            "tomateto.services.discovery.domain.discovery",
            {
                "TrendingRun": "trending_runs",
                "TrendingPostSnapshot": "trending_post_snapshots",
                "TrendingDishSnapshot": "trending_dish_snapshots",
                "TrendingTagSnapshot": "trending_tag_snapshots",
            },
        ),
    ],
)
def test_import_package_registers_entities(package: str, classes: dict[str, str]) -> None:
    process = multiprocessing.get_context("spawn").Process(
        target=_check_package, args=(package, classes)
    )
    process.start()
    process.join(timeout=20)
    if process.is_alive():
        process.terminate()
        process.join()
        pytest.fail("Package import timed out")
    assert process.exitcode == 0
