"""Export JSON schemas for published models to docs/schemas/.

Run from the repo root:
    python backend/scripts/export_schemas.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

# Allow running from repo root without installing the package.
sys.path.insert(0, str(Path(__file__).parent.parent))

from pydantic import TypeAdapter  # noqa: E402

from app.autopsy.models import AutopsyReport  # noqa: E402
from app.ritual.models import RitualConfig, RitualEvent, RitualResult  # noqa: E402

SCHEMAS_DIR = Path(__file__).parent.parent.parent / "docs" / "schemas"
SCHEMAS_DIR.mkdir(parents=True, exist_ok=True)

schema = AutopsyReport.model_json_schema()
out = SCHEMAS_DIR / "autopsy_report.json"
out.write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")
print(f"Written {out}")

for filename, json_schema in (
    ("ritual_config.json", RitualConfig.model_json_schema()),
    ("ritual_result.json", RitualResult.model_json_schema()),
    ("ritual_event.json", TypeAdapter(RitualEvent).json_schema()),
):
    target = SCHEMAS_DIR / filename
    target.write_text(json.dumps(json_schema, indent=2) + "\n", encoding="utf-8")
    print(f"Written {target}")
