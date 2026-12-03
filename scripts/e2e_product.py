"""Run every product scenario and write reports/e2e-report.tsv."""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.e2e_scenarios import SCENARIOS

REPORT = ROOT / "reports" / "e2e-report.tsv"
SUMMARY = ROOT / "reports" / "e2e-summary.txt"


def main() -> int:
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    lines = ["scenario\tresult\tnote"]
    passed = 0
    failed = []
    for name, scenario in SCENARIOS:
        try:
            note = scenario() or ""
            lines.append(f"{name}\tpass\t{note.replace(chr(9), ' ')}")
            passed += 1
            print(f"pass  {name}")
        except Exception as exc:
            note = str(exc).replace("\n", " ").replace("\t", " ")
            lines.append(f"{name}\tfail\t{note}")
            failed.append(name)
            print(f"fail  {name}: {note}")
            traceback.print_exc()
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    total = len(SCENARIOS)
    summary = [
        f"{passed}/{total} scenarios passed.",
        "print_ready stays 0 because the sample photographs are about 1280 pixels wide and are not stretched to 300 dpi.",
        "Slots with no matching photograph stay empty. A mismatch is not placed.",
    ]
    if failed:
        summary.append("Failed: " + ", ".join(failed) + ".")
    else:
        summary.append("Every scenario in this report passed.")
    SUMMARY.write_text("\n".join(summary) + "\n", encoding="utf-8")
    print("\n".join(summary))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
