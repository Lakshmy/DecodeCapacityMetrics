# Extract Copilot Usage from Fabric Capacity Metrics App

This script extracts Copilot and AI operation usage data from the Microsoft Fabric Capacity Metrics App semantic model. It queries the **Item History** tables via the Fabric REST API (DAX `executeQueries` endpoint) and writes the results to a CSV file.

## Output Columns

| Column | Description |
|--------|-------------|
| ExtractionDate | Timestamp of when the extraction was run |
| Day | Date of the operation |
| User | User who performed the operation |
| Workspace | Fabric workspace name |
| ArtifactKind | Type of artifact (e.g., DataAgent) |
| ArtifactName | Name of the artifact |
| OperationName | Operation type (e.g., AI Query, Copilot In Fabric) |
| OperationStartTime | When the operation started |
| OperationEndTime | When the operation ended |
| Status | Operation status (e.g., Success) |
| SKU_CU_by_timepoint | Capacity Units consumed |

## DAX Query

The script builds a DAX query against the following tables in the Capacity Metrics semantic model:

| Table | Columns Used |
|-------|-------------|
| `Item History User List` | `user` |
| `Item History Operation Name List` | `OperationName` |
| `Item History Main` | `OperationName`, `ArtifactKind`, `ArtifactName` |
| `Item History Operation Detail` | `Day`, `OperationStartTime`, `OperationEndTime`, `Status` |
| `Items` | `Workspace name` |

**Measure:** `'All Measures'[SKU CU by timepoint]`

```dax
DEFINE
    VAR __OpFilter =
        TREATAS({"AI Query", "Copilot In Fabric"}, 'Item History Operation Name List'[OperationName])
    VAR __OpFilter2 =
        TREATAS({"AI Query", "Copilot In Fabric"}, 'Item History Main'[OperationName])
    VAR __DateFilter =
        FILTER(
            'Item History Operation Detail',
            'Item History Operation Detail'[Day] >= DATE(2026,5,12)
            && 'Item History Operation Detail'[Day] < DATE(2026,5,13)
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
```

> The date range in `__DateFilter` is dynamically set based on the `--days` argument.

## Prerequisites

1. **Python 3.10+**

2. **Install dependencies:**

   ```bash
   pip install azure-identity requests
   ```

3. **Azure CLI login:**

   ```bash
   az login
   ```

4. **Access** to the Fabric Capacity Metrics App semantic model in your workspace.

## Configuration

The script uses these environment variables (or falls back to defaults):

| Variable | Description | Default |
|----------|-------------|---------|
| `FABRIC_WORKSPACE_ID` | Workspace ID containing the Capacity Metrics dataset | `86e39d76-ef69-4a88-a3d5-4f4afba02916` |
| `FABRIC_SEMANTIC_MODEL_ID` | Semantic model (dataset) ID | `42727d86-f00a-4eba-8ef9-890558c47e6e` |

You can also override these via the `--workspace-id` and `--dataset-id` command-line arguments.

## Usage

```bash
# Extract last 1 day of Copilot/AI operations (default)
python extract_copilot_usage.py

# Extract last 7 days
python extract_copilot_usage.py --days 7

# Preview the DAX query without executing
python extract_copilot_usage.py --dry-run

# Specify custom output file
python extract_copilot_usage.py --days 7 --output my_report.csv

# Override workspace and dataset IDs
python extract_copilot_usage.py --workspace-id <ID> --dataset-id <ID>
```

## Command-Line Arguments

| Argument | Description | Default |
|----------|-------------|---------|
| `--days N` | Number of past days to extract | `1` |
| `--workspace-id ID` | Fabric workspace ID | env or built-in default |
| `--dataset-id ID` | Semantic model (dataset) ID | env or built-in default |
| `--output FILE` | Output CSV file path | `output_<YYYYMMDDHHmmss>.csv` |
| `--dry-run` | Print the DAX query without executing | — |
