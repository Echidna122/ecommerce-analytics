"""Build an offline dashboard using aggregate data only."""

import json
from pathlib import Path

import pandas as pd


def main():
    reports = Path("reports")
    keys = "operations states sellers categories segments experience cohorts capacity metrics explanations"
    data = {
        k: json.loads(pd.read_csv(reports / f"{k}.csv").to_json(orient="records"))
        for k in keys.split()
    }
    data["model"] = json.loads((reports / "model.json").read_text())
    template = Path("web/index.html").read_text(encoding="utf-8")
    payload = json.dumps(data, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    (reports / "dashboard.html").write_text(template.replace("__DATA__", payload), encoding="utf-8")


if __name__ == "__main__":
    main()
