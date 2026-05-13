"""
Extract Copilot usage from Microsoft Fabric Capacity Metrics App.

This script queries the semantic model behind the Fabric Capacity Metrics App
using DAX queries via the Fabric REST API, extracts Copilot and AI operations
from the Item History tables, and writes results to a CSV file.

Prerequisites:
    pip install azure-identity requests

Authentication:
    Uses AzureCliCredential (requires: az login)

Usage:
    # Extract all Copilot/AI operations (default)
    python extract_copilot_usage.py

    # Extract last 7 days
    python extract_copilot_usage.py --days 7

    # Preview the DAX query without executing
    python extract_copilot_usage.py --dry-run
"""

import argparse
import csv
import logging
import os
from datetime import datetime, timedelta, timezone

import requests
from azure.identity import AzureCliCredential

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration – update these or set as environment variables
# ---------------------------------------------------------------------------
WORKSPACE_ID = os.environ.get(
    "FABRIC_WORKSPACE_ID", "86e39d76-ef69-4a88-a3d5-4f4afba02916"
)
SEMANTIC_MODEL_ID = os.environ.get(
    "FABRIC_SEMANTIC_MODEL_ID", "42727d86-f00a-4eba-8ef9-890558c47e6e"
)

FABRIC_API_BASE = "https://api.powerbi.com/v1.0/myorg"
FABRIC_SCOPE = "https://analysis.windows.net/powerbi/api/.default"

# Copilot/AI operation names to filter on
COPILOT_OPERATIONS = ["AI Query", "Copilot In Fabric"]

# CSV column order
CSV_COLUMNS = [
    "ExtractionDate",
    "Day",
    "User",
    "Workspace",
    "ArtifactKind",
    "ArtifactName",
    "OperationName",
    "OperationStartTime",
    "OperationEndTime",
    "Status",
    "SKU_CU_by_timepoint",
]


def get_access_token() -> str:
    """Acquire an access token using Azure CLI credentials."""
    credential = AzureCliCredential()
    token = credential.get_token(FABRIC_SCOPE)
    return token.token


def execute_dax_query(token: str, workspace_id: str, dataset_id: str, dax: str) -> dict:
    """Execute a DAX query against a Fabric semantic model."""
    url = f"{FABRIC_API_BASE}/groups/{workspace_id}/datasets/{dataset_id}/executeQueries"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    body = {
        "queries": [{"query": dax}],
        "serializerSettings": {"includeNulls": True},
    }

    logger.info("Executing DAX query against dataset %s ...", dataset_id)
    resp = requests.post(url, headers=headers, json=body, timeout=120)

    if resp.status_code != 200:
        logger.error("DAX query failed (%s): %s", resp.status_code, resp.text)
        resp.raise_for_status()

    return resp.json()


def build_dax(start_date: datetime, end_date: datetime) -> str:
    """
    Build a DAX query against the Item History tables in the Capacity Metrics model.

    Tables / columns used:
      - Item History User List         : user
      - Item History Operation Name List: OperationName
      - Item History Main              : OperationName, ArtifactKind, ArtifactName
      - Item History Operation Detail  : Day, OperationStartTime, OperationEndTime, Status
      - Items                          : Workspace name

    Measures:
      - 'All Measures'[SKU CU by timepoint]
    """
    sd = start_date.strftime("DATE(%Y,%m,%d)").replace(",0", ",")
    ed = end_date.strftime("DATE(%Y,%m,%d)").replace(",0", ",")

    op_list = ", ".join(f'"{op}"' for op in COPILOT_OPERATIONS)

    dax = f"""
DEFINE
    VAR __OpFilter =
        TREATAS({{{op_list}}}, 'Item History Operation Name List'[OperationName])
    VAR __OpFilter2 =
        TREATAS({{{op_list}}}, 'Item History Main'[OperationName])
    VAR __DateFilter =
        FILTER(
            'Item History Operation Detail',
            'Item History Operation Detail'[Day] >= {sd}
            && 'Item History Operation Detail'[Day] < {ed}
        )
    VAR __Core =
        SUMMARIZECOLUMNS(
            'Item History User List'[user],
            'Items'[Workspace name],
            'Item History Main'[OperationName],
            'Item History Main'[ArtifactKind],
            'Item History Main'[ArtifactName],
            'Item History Operation Detail'[Day],
            'Item History Operation Detail'[OperationStartTime],
            'Item History Operation Detail'[OperationEndTime],
            'Item History Operation Detail'[Status],
            __OpFilter,
            __OpFilter2,
            __DateFilter,
            "SKU_CU_by_timepoint", 'All Measures'[SKU CU by timepoint]
        )
EVALUATE __Core
ORDER BY
    'Item History Operation Detail'[Day] DESC,
    'Item History User List'[user],
    'Item History Main'[OperationName]
"""
    return dax.strip()


def parse_dax_response(response: dict) -> list[dict]:
    """Parse the DAX executeQueries API response into a list of dicts."""
    rows = []
    results = response.get("results", [])
    if not results:
        return rows

    tables = results[0].get("tables", [])
    if not tables:
        return rows

    table = tables[0]
    for row_data in table.get("rows", []):
        row = {}
        for key, value in row_data.items():
            clean = key.split("[")[-1].rstrip("]") if "[" in key else key
            row[clean] = value
        rows.append(row)

    return rows


def normalize_row(raw_row: dict, extraction_date: str) -> dict:
    """Map raw DAX row keys to CSV column names."""
    return {
        "ExtractionDate": extraction_date,
        "Day": (raw_row.get("Day") or "")[:10],
        "User": raw_row.get("user", ""),
        "Workspace": raw_row.get("Workspace name", ""),
        "ArtifactKind": raw_row.get("ArtifactKind", ""),
        "ArtifactName": raw_row.get("ArtifactName", ""),
        "OperationName": raw_row.get("OperationName", ""),
        "OperationStartTime": raw_row.get("OperationStartTime", ""),
        "OperationEndTime": raw_row.get("OperationEndTime", ""),
        "Status": raw_row.get("Status", ""),
        "SKU_CU_by_timepoint": raw_row.get("SKU_CU_by_timepoint", 0),
    }


def write_csv(rows: list[dict], csv_path: str):
    """Write rows to a CSV file."""
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def print_summary(rows: list[dict]):
    """Print a summary of extracted data to the console."""
    if not rows:
        logger.info("No data to summarize.")
        return

    summary: dict[str, dict] = {}
    for r in rows:
        user = r["User"] or "(empty)"
        op = r["OperationName"] or "N/A"
        key = f"{user} | {op}"
        if key not in summary:
            summary[key] = {"count": 0, "cu": 0.0}
        summary[key]["count"] += 1
        summary[key]["cu"] += float(r["SKU_CU_by_timepoint"] or 0)

    print("\n" + "=" * 85)
    print("COPILOT / AI OPERATIONS SUMMARY")
    print("=" * 85)
    print(f"{'User | Operation':<60} {'Count':>8} {'CU':>12}")
    print("-" * 85)
    for key, vals in sorted(summary.items(), key=lambda x: x[1]["cu"], reverse=True):
        print(f"{key:<60} {vals['count']:>8} {vals['cu']:>12.0f}")
    print("-" * 85)
    total_count = sum(v["count"] for v in summary.values())
    total_cu = sum(v["cu"] for v in summary.values())
    print(f"{'TOTAL':<60} {total_count:>8} {total_cu:>12.0f}")
    print("=" * 85 + "\n")


def main():
    parser = argparse.ArgumentParser(
        description="Extract Copilot usage from Fabric Capacity Metrics App"
    )
    parser.add_argument(
        "--days",
        type=int,
        default=1,
        help="Number of past days to extract. Default: 1 (yesterday).",
    )
    parser.add_argument(
        "--workspace-id",
        default=WORKSPACE_ID,
        help="Fabric workspace ID containing the Capacity Metrics dataset.",
    )
    parser.add_argument(
        "--dataset-id",
        default=SEMANTIC_MODEL_ID,
        help="Semantic model (dataset) ID for the Capacity Metrics App.",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Output CSV file path. Default: output_<timestamp>.csv",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the DAX query without executing it.",
    )

    args = parser.parse_args()

    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    end_date = today
    start_date = today - timedelta(days=args.days)

    dax = build_dax(start_date, end_date)

    if args.dry_run:
        print(
            f"Extracting {args.days} day(s) of data: "
            f"{start_date.strftime('%Y-%m-%d')} to {end_date.strftime('%Y-%m-%d')}"
        )
        print("\nDAX Query:")
        print(dax)
        return

    logger.info(
        "Extracting %d day(s) of data: %s to %s",
        args.days,
        start_date.strftime("%Y-%m-%d"),
        end_date.strftime("%Y-%m-%d"),
    )
    logger.info("Authenticating with Azure CLI credentials...")
    token = get_access_token()

    response = execute_dax_query(token, args.workspace_id, args.dataset_id, dax)
    raw_rows = parse_dax_response(response)
    logger.info("Retrieved %d rows from Capacity Metrics App.", len(raw_rows))

    if not raw_rows:
        logger.warning(
            "No data found for the last %d day(s) (%s to %s). "
            "Try increasing --days.",
            args.days,
            start_date.strftime("%Y-%m-%d"),
            end_date.strftime("%Y-%m-%d"),
        )
        return

    extraction_date = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    rows = [normalize_row(r, extraction_date) for r in raw_rows]

    csv_path = args.output or (
        f"output_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}.csv"
    )
    write_csv(rows, csv_path)
    logger.info("Wrote %d rows to %s", len(rows), csv_path)

    print_summary(rows)


if __name__ == "__main__":
    main()
