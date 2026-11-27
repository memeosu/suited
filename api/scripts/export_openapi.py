"""Write the API's OpenAPI description to web/openapi.json.

The web app's TypeScript types are generated from that file (``npm run gen:api``), and CI
fails if either is out of date.
"""

import json
from pathlib import Path

from pokerapi.main import create_app
from pokerapi.settings import Settings

OUT = Path(__file__).resolve().parents[2] / "web" / "openapi.json"

spec = create_app(Settings(database_url="sqlite://")).openapi()
OUT.write_text(json.dumps(spec, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
print(f"wrote {OUT}")
