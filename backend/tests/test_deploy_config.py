"""Deploy settings that only take effect on the live host: a test is how a lost line gets noticed."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_live_model_calls_time_out_after_25_seconds() -> None:
    blueprint = (ROOT / "render.yaml").read_text(encoding="utf-8")
    assert re.search(r'key: LLM_TIMEOUT_S\s+value: "25"', blueprint)


def test_image_limits_malloc_arenas() -> None:
    dockerfile = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"^ENV MALLOC_ARENA_MAX=2$", dockerfile, re.M)


def test_an_open_order_stream_cannot_hold_up_a_deploy() -> None:
    dockerfile = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"--timeout-graceful-shutdown 5\b", dockerfile)
