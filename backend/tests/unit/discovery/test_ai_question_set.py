"""Keep the S10 question set and its answer key stable for the S11 NFR-15 run."""

import hashlib
import json
from pathlib import Path


def test_frozen_question_set_matches_the_s10_baseline() -> None:
    path = Path(__file__).resolve().parents[3] / "data" / "ai_questions_20.json"
    dataset = json.loads(path.read_text(encoding="utf-8"))
    questions = dataset["questions"]
    assert [item["id"] for item in questions] == list(range(1, 21))
    assert len({item["question"] for item in questions}) == 20
    # Hash the content, so a CRLF checkout or pretty-printing cannot change the result.
    content = json.dumps(dataset, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    expected = "8174b65e9102366f9014544fea6c1a2dd8773a8d061ef44cfb3e06943c9d55d4"
    assert hashlib.sha256(content.encode("utf-8")).hexdigest() == expected
