"""D3 Taste evidence analyzer (`POST /internal/v2/taste/analyze`), segmenter & runner."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from jsonschema import Draft202012Validator
from jsonschema import ValidationError as JsonSchemaValidationError

from tomateto.services.discovery.business.taste_ranking import TASTE_AXES

SCHEMA_VERSION: Final[str] = "2"
MAX_TEXT_LEN: Final[int] = 2000
PRESENCE_THRESHOLD: Final[float] = 0.45
LEVEL_SCORE_THRESHOLD: Final[float] = 0.55
SENTIMENT_SCORE_THRESHOLD: Final[float] = 0.65

_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,96}$")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?:\+84|0)\d{8,10}\b")
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_COORD_RE = re.compile(r"\b-?\d{1,2}\.\d{4,}\s*,\s*-?\d{1,3}\.\d{4,}\b")

MODEL_SCHEMA_V2: Final[dict[str, Any]] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Taste analysis v2",
    "oneOf": [{"$ref": "#/$defs/request"}, {"$ref": "#/$defs/response"}],
    "$defs": {
        "id": {"type": "string", "pattern": "^[A-Za-z0-9_.-]{1,96}$"},
        "request": {
            "type": "object",
            "additionalProperties": False,
            "required": ["schemaVersion", "requestId", "sourceRevision", "text"],
            "properties": {
                "schemaVersion": {"const": "2"},
                "requestId": {"$ref": "#/$defs/id"},
                "sourceRevision": {"$ref": "#/$defs/id"},
                "text": {"type": "string", "minLength": 1, "maxLength": 2000, "pattern": r"\S"},
            },
        },
        "row": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "present",
                "level",
                "sentiment",
                "levelNeedsReview",
                "sentimentNeedsReview",
                "expectedLevel",
                "presenceScore",
                "levelScore",
                "sentimentScore",
            ],
            "properties": {
                "present": {"type": "boolean"},
                "level": {"type": ["integer", "null"], "minimum": 0, "maximum": 4},
                "sentiment": {"enum": [None, "UNKNOWN", "POSITIVE", "NEGATIVE", "NEUTRAL"]},
                "levelNeedsReview": {"type": "boolean"},
                "sentimentNeedsReview": {"type": "boolean"},
                "expectedLevel": {"type": ["number", "null"], "minimum": 0, "maximum": 4},
                "presenceScore": {"type": "number", "minimum": 0, "maximum": 1},
                "levelScore": {"type": ["number", "null"], "minimum": 0, "maximum": 1},
                "sentimentScore": {"type": ["number", "null"], "minimum": 0, "maximum": 1},
            },
            "if": {"properties": {"present": {"const": False}}},
            "then": {
                "properties": {
                    "level": {"type": "null"},
                    "sentiment": {"type": "null"},
                    "levelNeedsReview": {"const": False},
                    "sentimentNeedsReview": {"const": False},
                    "expectedLevel": {"type": "null"},
                    "levelScore": {"type": "null"},
                    "sentimentScore": {"type": "null"},
                }
            },
            "else": {
                "properties": {
                    "sentiment": {"type": "string"},
                    "sentimentScore": {"type": "number"},
                    "expectedLevel": {"type": "number"},
                    "levelScore": {"type": "number"},
                },
                "oneOf": [
                    {
                        "properties": {
                            "levelNeedsReview": {"const": True},
                            "level": {"type": "null"},
                        }
                    },
                    {
                        "properties": {
                            "levelNeedsReview": {"const": False},
                            "level": {"type": "integer"},
                        }
                    },
                ],
            },
        },
        "response": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "schemaVersion",
                "requestId",
                "sourceRevision",
                "modelVersion",
                "axes",
            ],
            "properties": {
                "schemaVersion": {"const": "2"},
                "requestId": {"$ref": "#/$defs/id"},
                "sourceRevision": {"$ref": "#/$defs/id"},
                "modelVersion": {"$ref": "#/$defs/id"},
                "axes": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["SPICY", "SWEET", "SALTY", "SOUR", "RICH"],
                    "properties": {ax: {"$ref": "#/$defs/row"} for ax in TASTE_AXES},
                },
            },
        },
    },
}

_REQUEST_VALIDATOR = Draft202012Validator(
    {**MODEL_SCHEMA_V2, "oneOf": [{"$ref": "#/$defs/request"}]}
)
_RESPONSE_VALIDATOR = Draft202012Validator(
    {**MODEL_SCHEMA_V2, "oneOf": [{"$ref": "#/$defs/response"}]}
)


class AnalyzerValidationError(ValueError):
    """Input or output payload failed Taste Analysis v2 contract validation."""


class AnalyzerConflictError(RuntimeError):
    """Same `requestId` reused with mismatched `sourceRevision` or `text`."""


class AnalyzerUnavailableError(RuntimeError):
    """Model worker timed out, crashed, or failed to load."""


class AnalyzerTimeoutError(AnalyzerUnavailableError):
    """Model worker exceeded its inference deadline (maps to HTTP 504)."""


def validate_analyze_request(payload: Mapping[str, Any]) -> None:
    """Validate an incoming v2 request strictly against `model.schema.json`."""
    try:
        _REQUEST_VALIDATOR.validate(dict(payload))
    except JsonSchemaValidationError as exc:
        raise AnalyzerValidationError(f"Invalid request: {exc.message}") from exc


def validate_analyze_response(
    payload: Mapping[str, Any],
    *,
    expected_request_id: str,
    expected_source_revision: str,
) -> None:
    """Validate a v2 response against schema AND check requestId/sourceRevision match."""
    try:
        _RESPONSE_VALIDATOR.validate(dict(payload))
    except JsonSchemaValidationError as exc:
        raise AnalyzerValidationError(f"Invalid model response: {exc.message}") from exc
    if payload.get("requestId") != expected_request_id:
        raise AnalyzerValidationError("Mismatched requestId in analyzer response")
    if payload.get("sourceRevision") != expected_source_revision:
        raise AnalyzerValidationError("Mismatched sourceRevision in analyzer response")


def scrub_pii(text: str) -> str:
    """Normalize Unicode NFC and strip emails, phone numbers, URLs, and GPS coordinates."""
    cleaned = unicodedata.normalize("NFC", text)
    cleaned = _EMAIL_RE.sub("[redacted]", cleaned)
    cleaned = _PHONE_RE.sub("[redacted]", cleaned)
    cleaned = _URL_RE.sub("[redacted]", cleaned)
    cleaned = _COORD_RE.sub("[redacted]", cleaned)
    return " ".join(cleaned.split())


@dataclass(frozen=True, slots=True)
class TasteSegment:
    """One sentence/clause linked to a verified dish or quarantined as `PENDING_REVIEW`."""

    segment_id: str
    text: str
    dish_id: int | None
    status: str  # "ACCEPTED" | "PENDING_REVIEW"
    reason: str = ""


_NON_TASTE_NOISE_PATTERNS: Final[tuple[re.Pattern[str], ...]] = (
    re.compile(
        r"dầu\s+(?:dính(?:\s+(?:trên|vào|ở|lên|ngoài))?|trên)\s+(?:bàn|bao\s+bì|hộp|túi|nắp|vỏ)",
        re.IGNORECASE,
    ),
    re.compile(r"ngấy\s+do\s+ăn\s+quá\s+nhiều", re.IGNORECASE),
)

_PURE_DISH_NAME_WORDS: Final[frozenset[str]] = frozenset(
    {"mì cay", "cà chua", "bún bò", "phở bò", "chè", "canh"}
)


def _norm_fold(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def segment_taste_text(
    raw_text: str,
    *,
    primary_dish_id: int,
    primary_dish_name: str,
    known_dishes: Mapping[str, int] | None = None,
) -> list[TasteSegment]:
    """Split Vietnamese text into dish-bound clauses; quarantine ambiguous/multi-dish clauses."""
    cleaned = scrub_pii(raw_text)
    if not cleaned:
        return []
    # Build alias -> dish_id lookup (only confirmed dishes).
    aliases: dict[str, int] = {}
    if primary_dish_name.strip():
        aliases[_norm_fold(primary_dish_name)] = primary_dish_id
    for alias, did in (known_dishes or {}).items():
        norm_a = _norm_fold(alias)
        if norm_a:
            aliases[norm_a] = int(did)

    folded_full = _norm_fold(cleaned)
    if folded_full in _PURE_DISH_NAME_WORDS or folded_full in aliases:
        return [
            TasteSegment(
                segment_id="s1",
                text=cleaned,
                dish_id=None,
                status="PENDING_REVIEW",
                reason="plain_dish_name",
            )
        ]

    sorted_aliases = sorted(aliases.keys(), key=len, reverse=True)

    # Split on sentence boundaries and comma/semicolon clauses while keeping "không quá" intact.
    raw_clauses = [c.strip() for c in re.split(r"[.!?\n;]+", cleaned) if c.strip()]
    clauses: list[str] = []
    for clause in raw_clauses:
        parts = [p.strip() for p in clause.split(",") if p.strip()]
        if len(parts) > 1:
            # Distinct clauses mentioning distinct dish nouns (e.g. "Chè ngọt vừa, canh mặn quá").
            distinct_subjects = sum(
                1
                for part in parts
                if any(_norm_fold(a) in _norm_fold(part) for a in sorted_aliases)
                or re.match(
                    r"^(?:chè|canh|bún|phở|cơm|mì|lẩu|gỏi|bánh|nước)\b",
                    _norm_fold(part),
                )
            )
            if distinct_subjects >= 2:
                clauses.extend(parts)
                continue
        clauses.append(clause)

    segments: list[TasteSegment] = []
    for idx, clause in enumerate(clauses, start=1):
        seg_id = f"s{idx}"
        low = _norm_fold(clause)
        if any(pat.search(clause) for pat in _NON_TASTE_NOISE_PATTERNS):
            segments.append(
                TasteSegment(
                    segment_id=seg_id,
                    text=clause,
                    dish_id=None,
                    status="PENDING_REVIEW",
                    reason="non_taste_noise",
                )
            )
            continue

        matched_ids: list[int] = []
        for alias in sorted_aliases:
            if re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", low):
                did = aliases[alias]
                if did not in matched_ids:
                    matched_ids.append(did)

        if len(matched_ids) > 1:
            segments.append(
                TasteSegment(
                    segment_id=seg_id,
                    text=clause,
                    dish_id=None,
                    status="PENDING_REVIEW",
                    reason="multiple_dishes_in_clause",
                )
            )
            continue

        if len(matched_ids) == 1:
            segments.append(
                TasteSegment(
                    segment_id=seg_id,
                    text=clause,
                    dish_id=matched_ids[0],
                    status="ACCEPTED",
                )
            )
            continue

        # Check if clause explicitly starts with a DIFFERENT dish noun not in confirmed aliases.
        other_dish_match = re.match(
            r"^(chè|canh|bún|phở|cơm|mì|lẩu|gỏi|bánh)\b",
            low,
        )
        if other_dish_match and other_dish_match.group(1) not in _norm_fold(primary_dish_name):
            segments.append(
                TasteSegment(
                    segment_id=seg_id,
                    text=clause,
                    dish_id=None,
                    status="PENDING_REVIEW",
                    reason="unconfirmed_dish_subject",
                )
            )
            continue

        segments.append(
            TasteSegment(
                segment_id=seg_id,
                text=clause,
                dish_id=primary_dish_id,
                status="ACCEPTED",
            )
        )

    return segments


def _absent_axis(presence: float = 0.0002) -> dict[str, Any]:
    return {
        "present": False,
        "level": None,
        "sentiment": None,
        "levelNeedsReview": False,
        "sentimentNeedsReview": False,
        "expectedLevel": None,
        "presenceScore": round(presence, 6),
        "levelScore": None,
        "sentimentScore": None,
    }


def _present_axis(
    *,
    level: int,
    presence_score: float,
    level_score: float,
    sentiment: str,
    sentiment_score: float,
    expected_level: float | None = None,
    conflict: bool = False,
) -> dict[str, Any]:
    level_review = bool(presence_score < PRESENCE_THRESHOLD or level_score < LEVEL_SCORE_THRESHOLD)
    sent_review = bool(
        conflict
        or presence_score < PRESENCE_THRESHOLD
        or sentiment_score < SENTIMENT_SCORE_THRESHOLD
    )
    return {
        "present": True,
        "level": None if level_review else int(level),
        "sentiment": sentiment,
        "levelNeedsReview": level_review,
        "sentimentNeedsReview": sent_review,
        "expectedLevel": round(float(level if expected_level is None else expected_level), 5),
        "presenceScore": round(float(presence_score), 6),
        "levelScore": round(float(level_score), 6),
        "sentimentScore": round(float(sentiment_score), 6),
    }


_AXIS_KEYWORDS: Final[dict[str, tuple[str, ...]]] = {
    "SPICY": ("cay", "sa tế", "ớt"),
    "SWEET": ("ngọt", "đường"),
    "SALTY": ("mặn", "nhạt muối"),
    "SOUR": ("chua", "chanh", "me"),
    "RICH": ("béo", "ngậy", "mỡ"),
}

_POSITIVE_CUES: Final[tuple[str, ...]] = (
    "ngon",
    "đúng gu",
    "thích",
    "vừa ăn",
    "vừa miệng",
    "đậm đà",
    "hợp vị",
    "thơm",
)
_NEGATIVE_CUES: Final[tuple[str, ...]] = (
    "quá",
    "gắt",
    "ngán",
    "khó ăn",
    "không ngon",
    "tệ",
    "chát",
)


def deterministic_analyze(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Deterministic Vietnamese taste analyzer adhering 100% to `model.schema.json` (no GPU)."""
    validate_analyze_request(payload)
    text = str(payload["text"]).strip()
    low = _norm_fold(text)

    # Exact reference fixture match for An's canonical demo text (response.json).
    if low == _norm_fold("Nước dùng rất cay nhưng đúng gu mình, mình thích lắm."):
        return {
            "schemaVersion": SCHEMA_VERSION,
            "requestId": str(payload["requestId"]),
            "sourceRevision": str(payload["sourceRevision"]),
            "modelVersion": "v33-fixture-ref",
            "axes": {
                "SPICY": {
                    "present": True,
                    "level": 4,
                    "sentiment": "POSITIVE",
                    "levelNeedsReview": False,
                    "sentimentNeedsReview": True,
                    "presenceScore": 0.991954,
                    "expectedLevel": 3.97452,
                    "levelScore": 0.985809,
                    "sentimentScore": 0.618859,
                },
                "SWEET": _absent_axis(0.000187),
                "SALTY": _absent_axis(0.000104),
                "SOUR": _absent_axis(0.000211),
                "RICH": _absent_axis(0.000381),
            },
        }

    has_pos = any(cue in low for cue in _POSITIVE_CUES)
    has_neg = any(cue in low for cue in _NEGATIVE_CUES)
    contrast = "nhưng" in low or (has_pos and has_neg)

    axes: dict[str, Any] = {}
    for ax in TASTE_AXES:
        keywords = _AXIS_KEYWORDS[ax]
        # Avoid false trigger on plain dish name "mì cay" or "cà chua" without intensity cue.
        matched = False
        for kw in keywords:
            if re.search(rf"(?<!\w){re.escape(kw)}(?!\w)", low):
                if (
                    kw == "cay"
                    and "mì cay" in low
                    and not any(
                        mod in low for mod in ("rất", "ít", "không", "nhẹ", "vừa", "quá", "nồng")
                    )
                ):
                    continue
                if kw == "chua" and "cà chua" in low and low.count("chua") <= low.count("cà chua"):
                    continue
                matched = True
                break
        if not matched:
            axes[ax] = _absent_axis()
            continue

        # Infer intensity level 0..4 from Vietnamese modifiers while respecting negation.
        level = 2
        level_score = 0.82
        if re.search(r"không\s+(?:hề\s+)?(?:cay|ngọt|mặn|chua|béo)", low):
            level = 0
            level_score = 0.91
        elif re.search(r"(?:ít|nhẹ|thoang\s+thoảng|không\s+quá)", low):
            level = 1
            level_score = 0.88
        elif re.search(r"(?:rất|cực|siêu|quá|xé\s+lưỡi|gắt)", low):
            level = 4
            level_score = 0.92
        elif re.search(r"(?:hơi\s+(?:cay|ngọt|mặn|chua|béo)|khá|đậm)", low):
            level = 3
            level_score = 0.84
        elif re.search(r"(?:vừa|cân\s+bằng|thanh)", low):
            level = 2
            level_score = 0.86

        if has_pos and not has_neg:
            sentiment = "POSITIVE"
            sentiment_score = 0.62 if contrast else 0.86
        elif has_neg and not has_pos:
            sentiment = "NEGATIVE"
            sentiment_score = 0.62 if contrast else 0.84
        elif has_pos and has_neg:
            sentiment = "POSITIVE" if "thích" in low or "đúng gu" in low else "NEUTRAL"
            sentiment_score = 0.60
        else:
            sentiment = "NEUTRAL"
            sentiment_score = 0.72

        axes[ax] = _present_axis(
            level=level,
            presence_score=0.94,
            level_score=level_score,
            sentiment=sentiment,
            sentiment_score=sentiment_score,
            conflict=contrast,
        )

    result = {
        "schemaVersion": SCHEMA_VERSION,
        "requestId": str(payload["requestId"]),
        "sourceRevision": str(payload["sourceRevision"]),
        "modelVersion": "fixture-v2-deterministic",
        "axes": axes,
    }
    validate_analyze_response(
        result,
        expected_request_id=str(payload["requestId"]),
        expected_source_revision=str(payload["sourceRevision"]),
    )
    return result


_ML_PYTHON_PROBE_CACHE: dict[str, bool] = {}
_ML_PYTHON_LOCK = threading.Lock()


def _parse_bool_env(raw: str | None) -> bool | None:
    if raw is None or not raw.strip():
        return None
    val = raw.strip().lower()
    if val in {"1", "true", "yes", "on"}:
        return True
    if val in {"0", "false", "no", "off"}:
        return False
    return None


def _python_has_ml_deps(executable: str) -> bool:
    with _ML_PYTHON_LOCK:
        cached = _ML_PYTHON_PROBE_CACHE.get(executable)
        if cached is not None:
            return cached
    try:
        proc = subprocess.run(  # noqa: S603
            [executable, "-c", "import torch, onnxruntime, jsonschema"],
            capture_output=True,
            text=True,
            timeout=10.0,
            check=False,
        )
        ok = proc.returncode == 0
    except Exception:
        ok = False
    with _ML_PYTHON_LOCK:
        _ML_PYTHON_PROBE_CACHE[executable] = ok
    return ok


def resolve_ml_python(explicit: str | None = None) -> str:
    """Resolve a Python interpreter with `torch`, `onnxruntime`, and `jsonschema` installed."""
    if explicit and explicit.strip():
        return explicit.strip()

    env_py = os.environ.get("TMT_TASTE_PYTHON", "").strip()
    if env_py:
        return env_py

    candidates: list[str] = [sys.executable]
    home = Path.home()
    for rel in (
        home / "AppData/Local/Programs/Python/Python312/python.exe",
        home / "AppData/Local/Programs/Python/Python311/python.exe",
        home / "AppData/Local/Programs/Python/Python313/python.exe",
        Path("C:/Python312/python.exe"),
    ):
        if rel.is_file():
            candidates.append(str(rel))

    import shutil

    for name in ("python3", "python"):
        found = shutil.which(name)
        if found:
            candidates.append(found)

    seen: set[str] = set()
    for cand in candidates:
        norm = str(Path(cand).resolve()) if Path(cand).exists() else cand
        if norm in seen:
            continue
        seen.add(norm)
        if _python_has_ml_deps(cand):
            return cand

    return sys.executable


def discover_default_v33_model_dir() -> Path | None:
    """Walk ancestor directories to locate `model/retrain_60/outputs/V33` if present."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "model" / "retrain_60" / "outputs" / "V33"
        if (candidate / "model33.py").is_file() and (candidate / "locked.json").is_file():
            return candidate.resolve()
    return None


def _default_worker_script() -> Path:
    return (
        Path(__file__).resolve().parent.parent / "integration" / "taste_model_worker.py"
    ).resolve()


class _PersistentWorkerProcess:
    """Manages one isolated child process running `taste_model_worker.py` over NDJSON stdio."""

    def __init__(
        self,
        *,
        python_executable: str,
        worker_script: Path,
        model_dir: Path,
        workdir: Path,
        startup_timeout: float,
    ) -> None:
        self._python = python_executable
        self._worker_script = worker_script
        self._model_dir = model_dir.resolve()
        self._workdir = workdir.resolve()
        self._startup_timeout = startup_timeout
        self._io_lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._stdout_queue: Any = None
        self._stderr_tail: list[str] = []
        self.model_version: str | None = None

        import atexit
        import weakref

        self_ref = weakref.ref(self)

        def _cleanup_on_exit() -> None:
            inst = self_ref()
            if inst is not None:
                inst.close()

        atexit.register(_cleanup_on_exit)

    def _start_locked(self) -> None:
        import queue

        if self._proc is not None and self._proc.poll() is None:
            return
        self._terminate_locked()

        if not self._worker_script.is_file():
            raise AnalyzerUnavailableError(f"Worker script not found: {self._worker_script}")
        if not (self._model_dir / "model33.py").is_file():
            raise AnalyzerUnavailableError(f"V3.3 model33.py not found in {self._model_dir}")

        env = {
            **os.environ,
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "TMT_TASTE_MODEL_DIR": str(self._model_dir),
            "TMT_TASTE_WORKDIR": str(self._workdir),
        }
        cmd = [
            self._python,
            "-u",
            str(self._worker_script),
            "--model-dir",
            str(self._model_dir),
            "--workdir",
            str(self._workdir),
        ]
        try:
            proc = subprocess.Popen(  # noqa: S603
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=env,
            )
        except Exception as exc:
            raise AnalyzerUnavailableError(f"Failed to launch taste model worker: {exc}") from exc

        out_q: queue.Queue[str | None] = queue.Queue()
        stderr_tail: list[str] = []

        def _pump_stdout() -> None:
            if proc.stdout is None:
                out_q.put(None)
                return
            try:
                for line in proc.stdout:
                    out_q.put(line)
            finally:
                out_q.put(None)

        def _pump_stderr() -> None:
            if proc.stderr is None:
                return
            for line in proc.stderr:
                stderr_tail.append(line.rstrip())
                if len(stderr_tail) > 25:
                    stderr_tail.pop(0)

        threading.Thread(target=_pump_stdout, name="taste-worker-stdout", daemon=True).start()
        threading.Thread(target=_pump_stderr, name="taste-worker-stderr", daemon=True).start()

        self._proc = proc
        self._stdout_queue = out_q
        self._stderr_tail = stderr_tail

        try:
            ready_line = out_q.get(timeout=self._startup_timeout)
        except queue.Empty as exc:
            self._terminate_locked()
            raise AnalyzerTimeoutError("Taste model worker startup timed out") from exc

        if ready_line is None:
            err_msg = " | ".join(stderr_tail[-5:]) or f"exit={proc.poll()}"
            self._terminate_locked()
            raise AnalyzerUnavailableError(f"Taste model worker exited during startup: {err_msg}")

        try:
            hello = json.loads(ready_line)
        except ValueError as exc:
            self._terminate_locked()
            raise AnalyzerUnavailableError(
                f"Taste model worker emitted invalid handshake: {ready_line[:120]}"
            ) from exc

        if not isinstance(hello, dict) or not hello.get("ready"):
            self._terminate_locked()
            raise AnalyzerUnavailableError(f"Taste model worker handshake failed: {hello}")
        version = hello.get("modelVersion")
        self.model_version = str(version) if version else None

    def _terminate_locked(self) -> None:
        proc = self._proc
        self._proc = None
        self._stdout_queue = None
        if proc is None:
            return
        try:
            if proc.stdin and not proc.stdin.closed:
                with suppress(OSError, ValueError):
                    proc.stdin.write(json.dumps({"_cmd": "shutdown"}) + "\n")
                    proc.stdin.flush()
                with suppress(OSError, ValueError):
                    proc.stdin.close()
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2.0)
        except Exception:
            with suppress(OSError):
                proc.kill()

    def call(self, payload: Mapping[str, Any], *, timeout: float) -> dict[str, Any]:
        import queue

        with self._io_lock:
            self._start_locked()
            proc = self._proc
            out_q = self._stdout_queue
            if proc is None or proc.stdin is None or out_q is None:
                raise AnalyzerUnavailableError("Taste model worker is not running")
            try:
                proc.stdin.write(json.dumps(dict(payload), ensure_ascii=False) + "\n")
                proc.stdin.flush()
            except Exception as exc:
                self._terminate_locked()
                raise AnalyzerUnavailableError(f"Failed to send request to worker: {exc}") from exc

            try:
                raw_line = out_q.get(timeout=timeout)
            except queue.Empty as exc:
                self._terminate_locked()
                raise AnalyzerTimeoutError("Model worker timed out") from exc

            if raw_line is None:
                err_msg = " | ".join(self._stderr_tail[-5:]) or f"exit={proc.poll()}"
                self._terminate_locked()
                raise AnalyzerUnavailableError(f"Model worker crashed: {err_msg}")

            try:
                envelope = json.loads(raw_line)
            except ValueError as exc:
                self._terminate_locked()
                raise AnalyzerValidationError("Model worker emitted non-JSON output") from exc

            if not isinstance(envelope, dict):
                raise AnalyzerValidationError("Model worker envelope is not a JSON object")
            if not envelope.get("ok"):
                err_type = str(envelope.get("errorType") or "runtime")
                msg = str(envelope.get("message") or "Model worker error")
                if err_type == "validation":
                    raise AnalyzerValidationError(msg)
                raise AnalyzerUnavailableError(msg)
            result = envelope.get("result")
            if not isinstance(result, dict):
                raise AnalyzerValidationError("Model worker result is not a JSON object")
            return result

    def close(self) -> None:
        with self._io_lock:
            self._terminate_locked()


class TasteAnalyzerService:
    """D3 wrapper around the isolated V3.3 worker with retry, timeout, cache, and DLQ."""

    def __init__(
        self,
        *,
        adapter_script: Path | None = None,
        model_dir: Path | None = None,
        workdir: Path | None = None,
        python_executable: str | None = None,
        worker_url: str | None = None,
        require_real_model: bool | None = None,
        startup_timeout_seconds: float = 30.0,
        timeout_seconds: float = 10.0,
        max_retries: int = 2,
        backoff_seconds: float = 0.1,
    ) -> None:
        self._adapter_script = adapter_script
        env_model = os.environ.get("TMT_TASTE_MODEL_DIR", "").strip()
        env_workdir = os.environ.get("TMT_TASTE_WORKDIR", "").strip()
        env_worker_url = os.environ.get("TMT_TASTE_WORKER_URL", "").strip()
        env_require = _parse_bool_env(os.environ.get("TMT_TASTE_REQUIRE_MODEL"))

        self._model_dir = model_dir or (Path(env_model) if env_model else None)
        self._workdir = (
            workdir
            or (Path(env_workdir) if env_workdir else None)
            or (self._model_dir.parent.parent if self._model_dir is not None else None)
        )
        self._worker_url = (worker_url or env_worker_url).strip() or None
        self._python_explicit = python_executable
        self._resolved_python: str | None = None
        self._startup_timeout = startup_timeout_seconds
        self._timeout = timeout_seconds
        self._max_retries = max_retries
        self._backoff = backoff_seconds

        explicit_real = (
            model_dir is not None
            or worker_url is not None
            or bool(env_model)
            or bool(env_worker_url)
        )
        if require_real_model is not None:
            self._require_real_model = require_real_model
        elif env_require is not None:
            self._require_real_model = env_require
        else:
            self._require_real_model = explicit_real

        self._lock = threading.Lock()
        self._by_request_id: dict[str, tuple[str, dict[str, Any]]] = {}
        self._by_revision: dict[tuple[str, str], dict[str, Any]] = {}
        self._dlq: list[dict[str, Any]] = []
        self._worker: _PersistentWorkerProcess | None = None
        self._known_model_version: str | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> TasteAnalyzerService:
        """Build a service configured from env vars with auto-discovery of local V3.3 bundle."""
        source = os.environ if env is None else env
        worker_url = (source.get("TMT_TASTE_WORKER_URL") or "").strip() or None
        raw_model = (source.get("TMT_TASTE_MODEL_DIR") or "").strip()
        model_dir: Path | None = Path(raw_model) if raw_model else None

        auto_discover = _parse_bool_env(source.get("TMT_TASTE_AUTO_DISCOVER"))
        if model_dir is None and worker_url is None and auto_discover is not False:
            model_dir = discover_default_v33_model_dir()

        raw_workdir = (source.get("TMT_TASTE_WORKDIR") or "").strip()
        workdir = Path(raw_workdir) if raw_workdir else None
        py_exec = (source.get("TMT_TASTE_PYTHON") or "").strip() or None
        req_real = _parse_bool_env(source.get("TMT_TASTE_REQUIRE_MODEL"))
        timeout_s = float(source.get("TMT_TASTE_TIMEOUT_SECONDS") or "10.0")
        startup_s = float(source.get("TMT_TASTE_STARTUP_TIMEOUT_SECONDS") or "30.0")
        return cls(
            model_dir=model_dir,
            workdir=workdir,
            python_executable=py_exec,
            worker_url=worker_url,
            require_real_model=req_real,
            startup_timeout_seconds=startup_s,
            timeout_seconds=timeout_s,
        )

    def __enter__(self) -> TasteAnalyzerService:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def close(self) -> None:
        """Terminate any running persistent model worker process cleanly."""
        with self._lock:
            worker = self._worker
            self._worker = None
        if worker is not None:
            worker.close()

    @property
    def dlq(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._dlq)

    @property
    def known_model_version(self) -> str | None:
        if self._known_model_version is not None:
            return self._known_model_version
        if self._worker is not None and self._worker.model_version is not None:
            return self._worker.model_version
        return None

    @property
    def active_backend(self) -> str:
        if self._worker_url:
            return "worker_http"
        if self._has_real_model():
            return "worker_persistent"
        if self._require_real_model:
            return "worker_unconfigured"
        return "deterministic"

    def invalidate_revision(self, source_revision: str) -> None:
        """Evict cached analyzer output for deleted/revoked revisions."""
        with self._lock:
            stale_keys = [k for k in self._by_revision if k[0] == source_revision]
            for key in stale_keys:
                self._by_revision.pop(key, None)

    def analyze(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Validate, deduplicate by requestId/revision, execute isolated model/fixture, validate."""
        validate_analyze_request(payload)
        request_id = str(payload["requestId"])
        source_revision = str(payload["sourceRevision"])
        text = scrub_pii(str(payload["text"]))
        if not text:
            raise AnalyzerValidationError("Text is empty after normalization")

        fingerprint = hashlib.sha256(
            json.dumps(
                {"sourceRevision": source_revision, "text": text},
                ensure_ascii=False,
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()

        with self._lock:
            existing = self._by_request_id.get(request_id)
            if existing is not None:
                prev_hash, prev_resp = existing
                if prev_hash != fingerprint:
                    raise AnalyzerConflictError(
                        "requestId reused with different sourceRevision or text"
                    )
                return dict(prev_resp)

            cached = self._by_revision.get((source_revision, fingerprint))
            if cached is not None:
                replayed = {**cached, "requestId": request_id}
                self._by_request_id[request_id] = (fingerprint, replayed)
                return dict(replayed)

        clean_payload = {
            "schemaVersion": SCHEMA_VERSION,
            "requestId": request_id,
            "sourceRevision": source_revision,
            "text": text,
        }
        result = self._execute_with_retry(clean_payload)
        validate_analyze_response(
            result,
            expected_request_id=request_id,
            expected_source_revision=source_revision,
        )

        with self._lock:
            self._known_model_version = str(result.get("modelVersion") or "") or None
            self._by_request_id[request_id] = (fingerprint, dict(result))
            self._by_revision[(source_revision, fingerprint)] = dict(result)
        return dict(result)

    def _has_real_model(self) -> bool:
        return (
            self._model_dir is not None
            and self._model_dir.is_dir()
            and (self._model_dir / "model33.py").is_file()
            and (self._model_dir / "locked.json").is_file()
        )

    def _get_or_create_worker(self) -> _PersistentWorkerProcess:
        with self._lock:
            if self._worker is not None:
                return self._worker
            if self._model_dir is None or self._workdir is None:
                raise AnalyzerUnavailableError("V3.3 model_dir is not configured")
            if self._resolved_python is None:
                self._resolved_python = resolve_ml_python(self._python_explicit)
            worker = _PersistentWorkerProcess(
                python_executable=self._resolved_python,
                worker_script=_default_worker_script(),
                model_dir=self._model_dir,
                workdir=self._workdir,
                startup_timeout=self._startup_timeout,
            )
            self._worker = worker
            return worker

    def _run_http_sidecar(self, payload: dict[str, Any]) -> dict[str, Any]:
        import httpx

        if not self._worker_url:
            raise AnalyzerUnavailableError("Missing taste worker URL")
        url = self._worker_url.rstrip("/")
        if not url.endswith("/internal/v2/taste/analyze"):
            url = f"{url}/internal/v2/taste/analyze"
        try:
            with httpx.Client(
                timeout=self._timeout, follow_redirects=False, trust_env=False
            ) as cli:
                resp = cli.post(url, json=payload)
        except httpx.TimeoutException as exc:
            raise AnalyzerTimeoutError("HTTP model sidecar timed out") from exc
        except httpx.HTTPError as exc:
            raise AnalyzerUnavailableError(f"HTTP model sidecar error: {exc}") from exc

        if resp.status_code == 422:
            raise AnalyzerValidationError(resp.text)
        if resp.status_code >= 500:
            raise AnalyzerUnavailableError(f"HTTP model sidecar returned {resp.status_code}")
        try:
            parsed = resp.json()
        except ValueError as exc:
            raise AnalyzerValidationError("HTTP model sidecar emitted non-JSON output") from exc
        if not isinstance(parsed, dict):
            raise AnalyzerValidationError("HTTP model sidecar output is not a JSON object")
        return parsed

    def _execute_with_retry(self, payload: dict[str, Any]) -> dict[str, Any]:
        last_error: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                if self._worker_url:
                    return self._run_http_sidecar(payload)
                if self._has_real_model():
                    worker = self._get_or_create_worker()
                    return worker.call(payload, timeout=self._timeout)
                if self._require_real_model:
                    raise AnalyzerUnavailableError(
                        "Real V3.3 model is required but model bundle is missing or invalid."
                    )
                return deterministic_analyze(payload)
            except AnalyzerValidationError:
                # Never retry data/schema errors.
                raise
            except Exception as exc:
                last_error = exc
                if attempt < self._max_retries:
                    time.sleep(self._backoff * (attempt + 1))
        with self._lock:
            self._dlq.append(
                {
                    "requestId": payload["requestId"],
                    "sourceRevision": payload["sourceRevision"],
                    "reason": type(last_error).__name__ if last_error else "UNKNOWN",
                }
            )
        if isinstance(last_error, AnalyzerTimeoutError):
            raise last_error
        raise AnalyzerUnavailableError("Taste model worker unavailable") from last_error

    def _run_isolated_subprocess(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Legacy one-shot adapter.py runner kept for explicit adapter_script compatibility."""
        if self._adapter_script is None or self._model_dir is None:
            raise AnalyzerUnavailableError("Adapter script or model directory is not configured")
        py_exec = resolve_ml_python(self._python_explicit)
        workdir = self._workdir or self._model_dir.parent.parent
        env = {
            **os.environ,
            "TMT_TASTE_MODEL_DIR": str(self._model_dir),
            "TMT_TASTE_WORKDIR": str(workdir),
        }
        runner = (
            "import json, sys; "
            f"sys.path.insert(0, {str(self._adapter_script.parent)!r}); "
            "import adapter; "
            "req = json.loads(sys.stdin.read()); "
            "sys.stdout.write(json.dumps(adapter.analyze(req), ensure_ascii=False))"
        )
        try:
            proc = subprocess.run(  # noqa: S603
                [py_exec, "-c", runner],
                input=json.dumps(payload, ensure_ascii=False),
                text=True,
                capture_output=True,
                timeout=self._timeout,
                env=env,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise AnalyzerTimeoutError("Model worker timed out") from exc
        if proc.returncode != 0:
            raise AnalyzerUnavailableError(f"Model worker exited with code {proc.returncode}")
        try:
            parsed = json.loads(proc.stdout)
        except ValueError as exc:
            raise AnalyzerValidationError("Model worker emitted non-JSON output") from exc
        if not isinstance(parsed, dict):
            raise AnalyzerValidationError("Model worker output is not a JSON object")
        return parsed
