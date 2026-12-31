"""Create a portable Power BI project with aggregate snapshots embedded in Power Query."""

import base64
import gzip
import hashlib
import json
from pathlib import Path

import pandas as pd

ROOT = Path("powerbi")
REPORT = ROOT / "Delivery.Report"
MODEL = ROOT / "Delivery.SemanticModel"
BASE = "https://developer.microsoft.com/json-schemas/fabric/"
D = REPORT / "definition"
money = '"R$" #,0'
pct = "0.00%"
count = "#,0"
CONFIG = {
    "Operations": (
        "operations",
        {
            "Delivered orders": ("SUM(Operations[orders])", count),
            "Merchandise value": ("SUM(Operations[gmv])", money),
            "Late deliveries": ("SUM(Operations[delays])", count),
            "Delay rate": ("DIVIDE([Late deliveries],[Delivered orders])", pct),
            "Delayed merchandise": ("SUM(Operations[delayed_gmv])", money),
            "Mean days": ("DIVIDE(SUM(Operations[days]),[Delivered orders])", "0.0"),
            "Star rating": ("DIVIDE(SUM(Operations[stars]),SUM(Operations[reviewed]))", "0.00"),
        },
    ),
    "Segments": (
        "segments",
        {
            "Customer count": ("SUM(Segments[buyers])", count),
            "Customer sales": ("SUM(Segments[gmv])", money),
            "Average sales per buyer": ("DIVIDE([Customer sales],[Customer count])", money),
            "Purchases per customer": ("DIVIDE(SUM(Segments[orders]),[Customer count])", "0.00"),
        },
    ),
    "Capacity": (
        "capacity",
        {
            "Orders reviewed": ("MAX(Capacity[flagged])", count),
            "Delays detected": ("MAX(Capacity[caught])", count),
            "Precision at capacity": ("MAX(Capacity[precision])", pct),
            "Recall at capacity": ("MAX(Capacity[recall])", pct),
            "Late order value": ("MAX(Capacity[delayed_gmv])", money),
        },
    ),
}


def write(path, obj):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def doc(path, kind, schema_version, **fields):
    write(path, {"$schema": BASE + kind + "/" + schema_version + "/schema.json", **fields})


def table(name, source, measures):
    data = pd.read_csv("reports/" + source + ".csv")
    if name == "Capacity":
        data["reach"] = data.reach.map(lambda x: f"{x:03d}%")
    types = {
        "i": ("int64", "Int64.Type"),
        "f": ("double", "type number"),
        "O": ("string", "type text"),
    }
    cols = []
    casts = []
    for key in data:
        model_type, mtype = types[data[key].dtype.kind]
        cols.append(
            {"name": key, "dataType": model_type, "sourceColumn": key, "summarizeBy": "none"}
        )
        casts.append('{"' + key + '", ' + mtype + "}")
    blob = base64.b64encode(
        gzip.compress(data.to_json(orient="records", double_precision=12).encode(), mtime=0)
    ).decode()
    m = [
        "let",
        '    Snapshot = Binary.FromText("' + blob + '", BinaryEncoding.Base64),',
        "    Rows = Table.FromRecords(Json.Document(Binary.Decompress(Snapshot, Compression.GZip))),",
        "    Typed = Table.TransformColumnTypes(Rows, {" + ", ".join(casts) + '}, "en-US")',
        "in",
        "    Typed",
    ]
    return {
        "name": name,
        "columns": cols,
        "measures": [
            {"name": n, "expression": e, "formatString": f} for n, (e, f) in measures.items()
        ],
        "partitions": [{"name": name, "mode": "import", "source": {"type": "m", "expression": m}}],
    }


def ident(name):
    return hashlib.sha256(name.encode()).hexdigest()[:20]


def page(table_name, title, charts):
    pid = ident(title)
    path = D / "pages" / pid
    doc(
        path / "page.json",
        "item/report/definition/page",
        "2.0.0",
        name=pid,
        displayName=title,
        displayOption="FitToPage",
        width=1280,
        height=720,
    )
    for i, (kind, label, x, y, w, h, roles) in enumerate(charts):
        vid = ident(title + label)
        state = {}
        for role, fields in roles.items():
            projections = []
            for field in fields:
                typ = "Measure" if field in CONFIG[table_name][1] else "Column"
                expr = {
                    typ: {"Expression": {"SourceRef": {"Entity": table_name}}, "Property": field}
                }
                projections.append(
                    {"field": expr, "queryRef": table_name + "." + field, "nativeQueryRef": field}
                )
            state[role] = {"projections": projections}
        objects = {
            "title": [
                {
                    "properties": {
                        "show": {"expr": {"Literal": {"Value": "true"}}},
                        "text": {"expr": {"Literal": {"Value": "'" + label + "'"}}},
                    }
                }
            ]
        }
        doc(
            path / "visuals" / vid / "visual.json",
            "item/report/definition/visualContainer",
            "2.1.0",
            name=vid,
            position={"x": x, "y": y, "width": w, "height": h, "z": i, "tabOrder": i},
            visual={
                "visualType": kind,
                "query": {"queryState": state},
                "visualContainerObjects": objects,
            },
        )
    return pid


def cards(measures):
    return [
        ("card", m, 20 + i * 312, 12, 300, 122, {"Values": [m]}) for i, m in enumerate(measures)
    ]


def plot(kind, title, category, measures, x, y, w, h):
    return (kind, title, x, y, w, h, {"Category": [category], "Y": measures})


def main():
    doc(
        ROOT / "Delivery.pbip",
        "pbip/pbipProperties",
        "1.0.0",
        version="1.0",
        artifacts=[{"report": {"path": "Delivery.Report"}}],
        settings={"enableAutoRecovery": True},
    )
    doc(
        MODEL / "definition.pbism",
        "item/semanticModel/definitionProperties",
        "1.0.0",
        version="1.0",
    )
    write(
        MODEL / "model.bim",
        {
            "name": "Delivery",
            "compatibilityLevel": 1600,
            "model": {
                "culture": "en-US",
                "defaultPowerBIDataSourceVersion": "powerBI_V3",
                "tables": [table(k, *v) for k, v in CONFIG.items()],
            },
        },
    )
    doc(
        REPORT / "definition.pbir",
        "item/report/definitionProperties",
        "2.0.0",
        version="4.0",
        datasetReference={"byPath": {"path": "../Delivery.SemanticModel"}},
    )
    doc(D / "version.json", "item/report/definition/versionMetadata", "1.0.0", version="2.0.0")
    doc(D / "report.json", "item/report/definition/report", "2.1.0", themeCollection={})
    pages = [
        page(
            "Operations",
            "Delivery performance",
            cards(["Delivered orders", "Merchandise value", "Delay rate", "Star rating"])
            + [
                plot(
                    "lineChart",
                    "Late deliveries by purchase month",
                    "period",
                    ["Delay rate"],
                    20,
                    145,
                    795,
                    265,
                ),
                plot(
                    "clusteredColumnChart",
                    "Merchandise value in BRL",
                    "period",
                    ["Merchandise value"],
                    20,
                    425,
                    795,
                    275,
                ),
                plot(
                    "clusteredBarChart",
                    "Late orders by destination",
                    "state",
                    ["Late deliveries"],
                    835,
                    145,
                    425,
                    555,
                ),
            ],
        ),
        page(
            "Segments",
            "Customer segments",
            cards(list(CONFIG["Segments"][1]))
            + [
                plot(
                    "clusteredBarChart",
                    "Customers by segment",
                    "segment",
                    ["Customer count"],
                    20,
                    148,
                    610,
                    540,
                ),
                plot(
                    "clusteredBarChart",
                    "Average sales per buyer in BRL",
                    "segment",
                    ["Average sales per buyer"],
                    650,
                    148,
                    610,
                    540,
                ),
            ],
        ),
        page(
            "Capacity",
            "Risk review capacity",
            [
                plot(
                    "lineChart",
                    "Precision and recall by share of test orders reviewed",
                    "reach",
                    ["Precision at capacity", "Recall at capacity"],
                    20,
                    10,
                    1240,
                    325,
                ),
                (
                    "tableEx",
                    "Historical review simulation",
                    20,
                    355,
                    1240,
                    345,
                    {
                        "Values": [
                            "reach",
                            "Orders reviewed",
                            "Delays detected",
                            "Precision at capacity",
                            "Recall at capacity",
                            "Late order value",
                        ]
                    },
                ),
            ],
        ),
    ]
    doc(
        D / "pages" / "pages.json",
        "item/report/definition/pagesMetadata",
        "1.0.0",
        pageOrder=pages,
        activePageName=pages[0],
    )


if __name__ == "__main__":
    main()
