"""Render a captured Sprint C Like trace. Input is the JSON written by test_like_trace."""

import json
import sys
from datetime import datetime
from html import escape
from pathlib import Path

STEPS = [
    ("edge.forward", "Edge", "Chuyển yêu cầu setLike"),
    ("router.forward", "Apollo Router", "Nhận yêu cầu GraphQL"),
    ("social.committed", "Social", "Lưu lượt thích và sự kiện"),
    ("redis.xadd", "Redis Streams", "Ghi sự kiện PostLiked"),
    ("relay.published", "Outbox Relay", "Nhận mã bản ghi từ Redis"),
    ("notification.acked", "Notification", "Lưu thông báo và xác nhận"),
]


def render(path: Path) -> str:
    trace = json.loads(path.read_text(encoding="utf8"))
    start = datetime.fromisoformat(trace["edge.forward"]["at"])
    offsets = [
        (datetime.fromisoformat(trace[k]["at"]) - start).total_seconds() * 1000 for k, _, _ in STEPS
    ]
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1060 570" width="1060" height="570">',
        "<title>Thời gian xử lý một lượt thích từ Edge đến Notification</title>",
        '<rect width="1060" height="570" fill="#f8fafc"/>',
        '<g font-family="Segoe UI,Arial,sans-serif" fill="#132b41">',
        '<text x="40" y="40" font-size="15" fill="#007968">ToMateTo  /  Sprint C  /  C-An2</text>',
        '<text x="40" y="82" font-size="31" font-weight="700">Từ lượt thích đến thông báo</text>',
        f'<text x="1015" y="82" text-anchor="end" font-size="30">{offsets[-1]:.1f} ms</text>',
        f'<text x="40" y="112" font-size="15">{start:%d/%m/%Y  ·  %H:%M:%S} UTC'
        "  ·  Thời gian tính từ lúc Edge chuyển yêu cầu</text>",
    ]
    for i, ((_, name, caption), elapsed) in enumerate(zip(STEPS, offsets, strict=True)):
        y = 154 + i * 46
        x = 452 + 430 * elapsed / max(max(offsets), 1)
        color = "#007968" if i in (0, 1, 2) else "#a13c19"
        svg.extend(
            [
                f'<text x="40" y="{y+6}" font-size="17" font-weight="600">{name}</text>',
                f'<text x="210" y="{y+6}" font-size="15">{caption}</text>',
                f'<path d="M452 {y} H882" stroke="#d8e2ec" stroke-width="3"/>',
                f'<path d="M452 {y} H{x}" stroke="{color}" stroke-width="3"/>',
                f'<circle cx="{x}" cy="{y}" r="6" fill="{color}"/>',
                f'<text x="1015" y="{y+6}" text-anchor="end" >{elapsed:.2f} ms</text>',
            ]
        )
    svg.append('<path d="M40 416 H1020" stroke="#cbd6e0"/>')
    for i, (label, step, key) in enumerate(
        [
            ("Request ID", "social.committed", "request_id"),
            ("Router trace ID", "router.forward", "trace_id"),
            ("PostLiked ID", "social.committed", "event_id"),
            ("Redis stream ID", "notification.acked", "stream_id"),
        ]
    ):
        value = escape(str(trace[step][key]))
        svg.append(f'<text x="40" y="{447+i*29}" font-size="15">{label}</text>')
        svg.append(f'<text x="210" y="{447+i*29}" font-family="monospace">{value}</text>')
    return "\n".join([*svg, "</g></svg>", ""])


if __name__ == "__main__":
    source = Path(sys.argv[1])
    source.with_suffix(".svg").write_text(render(source), encoding="utf8")
