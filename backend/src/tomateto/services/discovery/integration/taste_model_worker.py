"""Isolated persistent worker for the locked V3.3 Vietnamese Taste Analysis model.

Running V3.3 (`model33.py`) mutates process CWD and `sys.path`, so it MUST execute in a
dedicated child process (NDJSON over stdin/stdout) or an isolated HTTP sidecar rather than
inside the FastAPI server process.

Protocol (stdin/stdout NDJSON):
  Startup emits one JSON line on real stdout:
    {"ready": true, "modelVersion": "v33-3466c39e5bff"}
  Each stdin line is a Taste Analysis v2 request JSON object; stdout emits one JSON line:
    {"ok": true, "result": <v2 response>}
    {"ok": false, "errorType": "validation"|"runtime", "message": "..."}
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import sys
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final

from jsonschema import Draft202012Validator
from jsonschema import ValidationError as JsonSchemaValidationError

AXES: Final[tuple[str, ...]] = ("SPICY", "SWEET", "SALTY", "SOUR", "RICH")
SCHEMA_VERSION: Final[str] = "2"

# Inline Taste Analysis v2 schema (identical to docs/quan_ly/httm/model.schema.json) so the
# worker has zero dependency on the backend virtualenv packages beyond jsonschema + ML libs.
_MODEL_SCHEMA_V2: Final[dict[str, Any]] = {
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
                    "properties": {ax: {"$ref": "#/$defs/row"} for ax in AXES},
                },
            },
        },
    },
}

_REQUEST_VALIDATOR = Draft202012Validator(
    {**_MODEL_SCHEMA_V2, "oneOf": [{"$ref": "#/$defs/request"}]}
)
_RESPONSE_VALIDATOR = Draft202012Validator(
    {**_MODEL_SCHEMA_V2, "oneOf": [{"$ref": "#/$defs/response"}]}
)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_locked_bundle(model_dir: Path, workdir: Path) -> str:
    """Verify required V3.3 artifacts and SHA-256 checksums declared in `locked.json`."""
    required = (
        model_dir / "model33.py",
        model_dir / "locked.json",
        model_dir / "taste.pt",
        model_dir / "context.cbm",
        workdir / "outputs/V32/infer32.py",
        workdir / "outputs/V31/v31.py",
        workdir / "semantic/model.onnx",
    )
    missing = [str(f) for f in required if not f.is_file()]
    if missing:
        raise RuntimeError(
            f"Incomplete V3.3 model bundle (missing: {', '.join(missing)}). "
            "Check TMT_TASTE_MODEL_DIR and TMT_TASTE_WORKDIR."
        )

    locked_path = model_dir / "locked.json"
    locked = json.loads(locked_path.read_text(encoding="utf-8-sig"))
    sha_map = locked.get("sha")
    if not isinstance(sha_map, dict) or not sha_map:
        raise RuntimeError("locked.json is missing required 'sha' integrity manifest")

    for rel_raw, expected_hash in sha_map.items():
        rel_norm = str(rel_raw).replace("\\", "/")
        candidate = (workdir / rel_norm).resolve()
        if not candidate.is_file():
            raise RuntimeError(f"Locked artifact missing: {candidate}")
        actual_hash = _sha256_file(candidate)
        if actual_hash != str(expected_hash).strip().lower():
            raise RuntimeError(
                f"SHA-256 mismatch for {rel_norm}: expected {expected_hash}, got {actual_hash}"
            )

    return "v33-" + _sha256_file(locked_path)[:12]


def _format_axis(
    present: bool,
    det: float,
    levels: Any,
    sentiments: Any,
    score: int,
    conflict: bool,
) -> dict[str, Any]:
    """Exact replica of `docs/quan_ly/httm/adapter.py::axis`."""
    row: dict[str, Any] = {
        "present": bool(present),
        "level": None,
        "sentiment": None,
        "levelNeedsReview": False,
        "sentimentNeedsReview": False,
        "presenceScore": round(float(det), 6),
        "expectedLevel": None,
        "levelScore": None,
        "sentimentScore": None,
    }
    if present:
        ls = float(levels[score])
        ss = float(max(sentiments))
        unclear = bool(float(det) < 0.45 or ls < 0.55)
        sent_idx = int(max(range(4), key=lambda idx: float(sentiments[idx])))
        row.update(
            level=None if unclear else int(score),
            levelNeedsReview=unclear,
            sentiment=("UNKNOWN", "POSITIVE", "NEGATIVE", "NEUTRAL")[sent_idx],
            sentimentNeedsReview=bool(conflict or float(det) < 0.45 or ss < 0.65),
            expectedLevel=round(sum(i * float(v) for i, v in enumerate(levels)), 5),
            levelScore=round(ls, 6),
            sentimentScore=round(ss, 6),
        )
    return row


class V33ModelRuntime:
    """Loaded V3.3 runtime holding MiniLM ONNX + SemNet MLP + CatBoost in memory."""

    def __init__(self, model_dir: Path, workdir: Path) -> None:
        self._model_dir = model_dir.resolve()
        self._workdir = workdir.resolve()
        self._lock = threading.Lock()
        self.model_version = verify_locked_bundle(self._model_dir, self._workdir)

        with contextlib.redirect_stdout(io.StringIO()):
            os.chdir(self._workdir)
            extra_paths = [
                str(self._model_dir),
                str(self._workdir / "outputs/V32"),
                str(self._workdir / "outputs/V31"),
                str(self._workdir),
                str(self._workdir / "extras"),
            ]
            for entry in reversed(extra_paths):
                if entry not in sys.path:
                    sys.path.insert(0, entry)

            import model33 as m  # type: ignore[import-not-found]

            if Path(m.__file__).resolve().parent != self._model_dir:
                raise RuntimeError(
                    f"Loaded model33 from unexpected path: {m.__file__} != {self._model_dir}"
                )
            if m.R.resolve() != self._workdir:
                raise RuntimeError(f"model33 root mismatch: {m.R.resolve()} != {self._workdir}")
            self._mod = m
            self._cfg = m.settings()
            self._net = m.load()
            computed_ver = "v33-" + m.sha(self._model_dir / "locked.json")[:12]
            if computed_ver != self.model_version:
                raise RuntimeError(
                    f"Model version mismatch: {computed_ver} != {self.model_version}"
                )

            # Bind bit-identical cached ONNX/Tokenizer and lexical projection loaders in-memory
            # so warm requests never reload the 470MB ONNX graph from disk per call.
            self._install_runtime_caches()

    def _install_runtime_caches(self) -> None:
        import numpy as np
        import onnxruntime as ort
        import run_semantic as rs  # type: ignore[import-not-found]
        import semantic_model as sm  # type: ignore[import-not-found]
        import torch
        from tokenizers import Tokenizer

        sd = self._workdir / "semantic"
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 5
        opts.inter_op_num_threads = 1
        session = ort.InferenceSession(
            str(sd / "model.onnx"),
            sess_options=opts,
            providers=["CPUExecutionProvider"],
        )
        tok = Tokenizer.from_file(str(sd / "tokenizer.json"))
        tok.enable_truncation(max_length=94)

        def _cached_enc(texts: list[str]) -> Any:
            zz = [tok.encode(x).ids for x in texts]
            order = sorted(range(len(zz)), key=lambda i: len(zz[i]))
            vec = np.empty((len(zz), 384), np.float32)
            for n in range(0, len(order), 96):
                ix = order[n : n + 96]
                mx = len(zz[ix[-1]])
                a = np.full((len(ix), mx), 1, np.int64)
                for i, k in enumerate(ix):
                    a[i, : len(zz[k])] = zz[k]
                mask = (a != 1).astype(np.int64)
                h = session.run(
                    None,
                    {
                        "input_ids": a,
                        "attention_mask": mask,
                        "token_type_ids": np.zeros_like(a),
                    },
                )[0]
                z = (h * mask[:, :, None]).sum(1)
                vec[ix] = z / np.maximum(1e-8, np.linalg.norm(z, axis=1, keepdims=True))
            return vec

        small_npz = np.load(str(self._workdir / "small.npz"))
        keep = small_npz["keep"].copy()
        scale = small_npz["scale"].copy()
        keys_names = json.loads((self._workdir / "keys.json").read_text(encoding="utf8"))
        use_cols = [
            i
            for i, v in enumerate(keep)
            if keys_names[v].startswith(
                (
                    "clause",
                    "phrase",
                    "near",
                    "range",
                    "direct",
                    "anchor",
                    "pair",
                    "gram",
                    "negated",
                    "pos-1",
                    "pos1",
                )
            )
        ]

        def _cached_stack(m_arr: Any, mi: Any, a_mat: Any) -> Any:
            b = (a_mat[:, keep].toarray() / scale).clip(0, 1)[:, use_cols]
            lex = np.zeros((*m_arr.shape[:2], len(use_cols)), np.float32)
            if len(mi):
                lex[tuple(np.asarray(mi).T)] = b
            mc = m_arr.copy()
            mc[:, :, :384] *= 10
            return torch.from_numpy(
                np.concatenate((mc, lex), axis=2).reshape(-1, 407 + lex.shape[2])
            )

        rs.enc = _cached_enc
        rs.stack = _cached_stack
        sm.stack = _cached_stack

        # Single warm-up pass so JIT/ONNX thread pools are primed before first client request.
        warm_rows = [{"review_id": "_warmup", "text": "Nước dùng vừa ăn."}]
        self._mod.passes(warm_rows, self._mod.v.capture(warm_rows), self._net)

    def analyze(self, data: Mapping[str, Any]) -> dict[str, Any]:
        payload = dict(data)
        try:
            _REQUEST_VALIDATOR.validate(payload)
        except JsonSchemaValidationError as exc:
            raise ValueError(f"Invalid request: {exc.message}") from exc

        with self._lock, contextlib.redirect_stdout(io.StringIO()):
            os.chdir(self._workdir)
            rows = [{"review_id": payload["requestId"], "text": payload["text"]}]
            d = self._mod.passes(rows, self._mod.v.capture(rows), self._net)
            z = self._mod.decide(d, **self._cfg)[0]
            axes: dict[str, Any] = {}
            for i, axis_name in enumerate(AXES):
                raw = d["z"][0, i]
                axes[axis_name] = _format_axis(
                    bool(z[i, 0]),
                    float(raw[0]),
                    raw[1:6],
                    z[i, 6:],
                    int(z[i, 1:6].argmax()),
                    bool(d["meta"][0, i, 0] < 0),
                )

        result = {
            "schemaVersion": SCHEMA_VERSION,
            "requestId": str(payload["requestId"]),
            "sourceRevision": str(payload["sourceRevision"]),
            "modelVersion": self.model_version,
            "axes": axes,
        }
        try:
            _RESPONSE_VALIDATOR.validate(result)
        except JsonSchemaValidationError as exc:
            raise RuntimeError(f"Model produced schema-invalid response: {exc.message}") from exc
        return result


def _run_stdio_loop(runtime: V33ModelRuntime) -> int:
    # Ensure UTF-8 streams on Windows regardless of console codepage.
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    real_stdout = sys.stdout
    real_stdout.write(
        json.dumps({"ready": True, "modelVersion": runtime.model_version}, ensure_ascii=False)
        + "\n"
    )
    real_stdout.flush()

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            if not isinstance(req, dict):
                raise ValueError("Request line must be a JSON object")
            if req.get("_cmd") == "ping":
                resp = {"ok": True, "modelVersion": runtime.model_version}
            elif req.get("_cmd") == "shutdown":
                real_stdout.write(json.dumps({"ok": True}, ensure_ascii=False) + "\n")
                real_stdout.flush()
                return 0
            else:
                result = runtime.analyze(req)
                resp = {"ok": True, "result": result}
        except ValueError as exc:
            resp = {"ok": False, "errorType": "validation", "message": str(exc)}
        except Exception as exc:  # noqa: BLE001
            resp = {"ok": False, "errorType": "runtime", "message": f"{type(exc).__name__}: {exc}"}
        real_stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
        real_stdout.flush()
    return 0


def _run_http_server(runtime: V33ModelRuntime, host: str, port: int) -> int:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def _send_json(self, status: int, body: Mapping[str, Any]) -> None:
            encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                self._send_json(200, {"status": "ok", "modelVersion": runtime.model_version})
                return
            self._send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/internal/v2/taste/analyze":
                self._send_json(404, {"error": "not_found"})
                return
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 16_384:
                self._send_json(422, {"error": "invalid_payload_size"})
                return
            try:
                raw = self.rfile.read(length)
                req = json.loads(raw.decode("utf-8"))
                if not isinstance(req, dict):
                    raise ValueError("Payload must be a JSON object")
                result = runtime.analyze(req)
            except ValueError as exc:
                self._send_json(422, {"error": "validation", "message": str(exc)})
                return
            except Exception as exc:  # noqa: BLE001
                self._send_json(503, {"error": "runtime", "message": str(exc)})
                return
            self._send_json(200, result)

    server = ThreadingHTTPServer((host, port), _Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Isolated V3.3 Vietnamese Taste Model Worker")
    parser.add_argument(
        "--model-dir",
        default=os.environ.get("TMT_TASTE_MODEL_DIR", ""),
        help="Path to V33 directory containing model33.py, locked.json, taste.pt, context.cbm",
    )
    parser.add_argument(
        "--workdir",
        default=os.environ.get("TMT_TASTE_WORKDIR", ""),
        help="Path to retrain_60 root directory (defaults to model_dir.parent.parent)",
    )
    parser.add_argument(
        "--serve-http",
        action="store_true",
        help="Run as an HTTP sidecar instead of stdin/stdout NDJSON worker.",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18090)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if not args.model_dir:
        sys.stderr.write("Missing --model-dir or TMT_TASTE_MODEL_DIR\n")
        return 2
    model_dir = Path(args.model_dir).resolve()
    workdir = Path(args.workdir).resolve() if args.workdir else model_dir.parent.parent.resolve()
    try:
        runtime = V33ModelRuntime(model_dir=model_dir, workdir=workdir)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"Failed to initialize V3.3 worker: {exc}\n")
        sys.stderr.flush()
        return 1

    if args.serve_http:
        return _run_http_server(runtime, args.host, args.port)
    return _run_stdio_loop(runtime)


if __name__ == "__main__":
    raise SystemExit(main())
