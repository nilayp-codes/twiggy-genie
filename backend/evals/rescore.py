"""Score a saved run again with the current scorer. Costs nothing: no model, no server, only the database.

    uv run python -m evals.rescore evals/reports/<run>.json

Used after fixing a scorer bug: the saved conversations are scored again and a new report is written
next to the old one (`..._rescored.md`). Runs saved before this existed have no conversation record
and cannot be re-scored.
"""

import json
import sys
from pathlib import Path

from evals import facts, report


def main(path: Path) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    world = facts.load_world()
    out: list[report.CaseResult] = []
    for raw in data["results"]:
        old = report.CaseResult(**raw)
        if not old.record:
            print(f"{old.case_id}: no saved conversation, kept as it was ({'PASS' if old.passed else 'FAIL'})")
            out.append(old)
            continue
        new = report.score_conversation(report.conv_from_record(old.record, world))
        if new.passed != old.passed:
            print(f"{old.case_id}: {'PASS' if old.passed else 'FAIL'} -> {'PASS' if new.passed else 'FAIL'}")
        out.append(new)
    target = path.with_name(path.stem + "_rescored")
    meta = {**data["meta"], "git_sha": data["meta"]["git_sha"] + " (re-scored)"}
    target.with_suffix(".json").write_text(json.dumps({"meta": meta, "results": [r.__dict__ for r in out]}, indent=1), encoding="utf-8")
    target.with_suffix(".md").write_text(report.render_markdown(meta, out), encoding="utf-8")
    s = report.summarise(out)
    print(f"{s['passed']}/{s['cases']} passed ({s['success_pct']}%), violations {s['violations_by_rule'] or 'none'}; report {target.with_suffix('.md')}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
