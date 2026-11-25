"""End to end on the synthetic_001 eval case: upload to export, through the HTTP API alone.

Proves, with the case's fake replies: a Matching suggestion used, a Naming suggestion used, a
derived Approval Type, and a re-check that re-derives it after Manufacturer is changed.
"""

import json
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from openpyxl import load_workbook

from app.config.bundle import ConfigBundle
from app.config.business_rules import FieldDefinition
from app.config.business_rules_checks import all_tables
from app.evals.case_loader import EVALS_DIR
from app.llm.fake_client import load_fake_replies
from tests.integration.api_helpers import ApiHarness, make_settings, open_api

RUN_ID = "run_0001"
ANTIBODY = "rec_0001"
CASE_DIR = EVALS_DIR / "cases" / "synthetic_001"

# Heading of the business rules table that lists the vendor names that make a record Prepared
LOADER_KEYS = ("container_type", "approval_type", "consumable_class")
BAL_VENDORS_HEADING = "BAL vendor names"


def read_matched_choice() -> str:
    """Return the list value the case's Matching reply suggests (matching.1.json)."""
    reply = json.loads((CASE_DIR / "fake_llm" / "matching.1.json").read_text(encoding="utf-8"))
    return reply["answers"][0]["choice"]


def find_field(bundle: ConfigBundle, key: str) -> FieldDefinition:
    """Return the extracted or derived loader field with this key."""
    return next(field for field in bundle.business_rules.fields if field.key == key)


def find_bal_vendor(bundle: ConfigBundle) -> str:
    """Return a BAL vendor name that is also on the Manufacturer list, so it is a valid value."""
    sheet = find_field(bundle, "manufacturer").lookup_sheet or ""
    manufacturers = bundle.lookup_lists.sheets[sheet]
    table = next(
        table for table in all_tables(bundle.business_rules) if table.heading == BAL_VENDORS_HEADING
    )
    names = [row["Name as written"] for row in table.active_rows()]
    return next(name for name in names if name in manufacturers)


def read_cell(api: ApiHarness, record_id: str, field: str) -> dict[str, Any]:
    """Return one cell of the review view."""
    view = api.client.get(f"/runs/{RUN_ID}/records").json()
    row = next(row for row in view["rows"] if row["record_id"] == record_id)
    return next(cell for cell in row["cells"] if cell["field"] == field)


def send_change(api: ApiHarness, number: int, change: dict[str, Any]) -> None:
    """Save one change for the antibody record and apply it with a re-check."""
    body = {"change_id": f"chg_{number:04d}", "record_id": ANTIBODY} | change
    assert api.post_changes(RUN_ID, [body]).status_code == 200
    assert api.client.post(f"/runs/{RUN_ID}/recheck").status_code == 200


def read_loader_row(api: ApiHarness, bundle: ConfigBundle) -> dict[str, Any]:
    """Export the run and return the antibody's loader row by column name."""
    export = api.client.post(f"/runs/{RUN_ID}/exports")
    assert export.status_code == 201, export.text
    export_id = export.json()["export_id"]
    loader = api.client.get(f"/runs/{RUN_ID}/exports/{export_id}/loader")
    sheet = load_workbook(BytesIO(loader.content)).active
    assert sheet is not None
    headers = bundle.export_template.headers
    assert list(next(sheet.iter_rows(values_only=True))) == headers
    rows = [
        dict(zip(headers, row, strict=True)) for row in sheet.iter_rows(min_row=2, values_only=True)
    ]
    name_column = bundle.business_rules.record_name_field().column
    return next(row for row in rows if row[name_column])


@pytest.mark.usefixtures("blank_environment")
def test_suggestions_are_used_approval_type_is_rederived_and_the_loader_has_them(
    tmp_path: Path, bundle: ConfigBundle
) -> None:
    """Upload, use both suggestions, change Manufacturer, re-check, and export the loader."""
    name_field = bundle.business_rules.record_name_field()
    matched = read_matched_choice()
    columns = {key: find_field(bundle, key).column for key in LOADER_KEYS}
    documents = sorted((CASE_DIR / "documents").iterdir())
    files = [(path.name, path.read_bytes()) for path in documents]
    with open_api(make_settings(tmp_path), load_fake_replies(CASE_DIR / "fake_llm")) as api:
        assert api.start_run(files).status_code == 202
        assert api.client.get(f"/runs/{RUN_ID}").json()["status"] == "in_review"
        # Both model steps ran: each suggestion is on its cell; the Matching one is not a value yet
        container = read_cell(api, ANTIBODY, "container_type")
        name = read_cell(api, ANTIBODY, name_field.key)
        assert container["suggestion"]["value"] == matched
        assert container["value"] is None
        assert name["suggestion"]["source"] == "naming"
        assert name["suggestion"]["value"] != name["value"]
        # A person uses both suggestions
        send_change(api, 1, {"type": "use_suggestion", "field": "container_type"})
        send_change(api, 2, {"type": "use_suggestion", "field": name_field.key})
        used = read_cell(api, ANTIBODY, "container_type")
        assert (used["value"], used["origin"]) == (matched, "from_suggestion")
        assert read_cell(api, ANTIBODY, name_field.key)["value"] == name["suggestion"]["value"]
        # Purchased (another vendor) and Critical set by a person give the Purchased row
        send_change(api, 3, {"type": "set_value", "field": "critical", "value": "Y"})
        class_before = read_cell(api, ANTIBODY, "consumable_class")["value"]
        before = read_cell(api, ANTIBODY, "approval_type")["value"]
        # Changing Manufacturer to BAL makes the record Prepared, so Approval Type is re-derived
        send_change(
            api, 4, {"type": "set_value", "field": "manufacturer", "value": find_bal_vendor(bundle)}
        )
        class_after = read_cell(api, ANTIBODY, "consumable_class")["value"]
        after = read_cell(api, ANTIBODY, "approval_type")["value"]
        assert class_before and class_after and class_before != class_after
        assert before and after and before != after
        # The exported loader row holds the used suggestions and the re-derived value
        row = read_loader_row(api, bundle)
    assert row[name_field.column] == name["suggestion"]["value"]
    assert row[columns["container_type"]] == matched
    assert row[columns["approval_type"]] == after
    assert row[columns["consumable_class"]] == class_after
