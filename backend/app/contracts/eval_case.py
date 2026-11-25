"""Eval case (CONTRACTS §9): `case.yaml`, the expected extraction and the seeded errors of a case.

Expected sources name a document and page or section, never chunk IDs. A field key missing from
a record's expected fields is "not labeled", not wrong. Field keys come from `business_rules.md`.
"""

from typing import Literal, Self

from pydantic import model_validator

from app.contracts.base import ContractModel
from app.contracts.extraction import ExtractedValue, FieldStatus
from app.contracts.verification import FieldVerdict, FindingSection

CaseSource = Literal["synthetic", "bioa"]


class EvalCaseInfo(ContractModel):
    """One eval case: where its documents come from, who labeled it, and against which rules."""

    id: str
    description: str
    source: CaseSource
    tags: list[str] = []
    labeled_by: str
    labeled_on: str
    business_rules_version: str


class ExpectedSource(ContractModel):
    """Where a record is expected: a document file name, plus a page or a section (or sheet)."""

    document: str
    page: int | None = None
    section: str | None = None


class ExpectedField(ContractModel):
    """The labeled status of one field, with its value (found) or its alternatives (conflicting)."""

    status: FieldStatus
    value: ExtractedValue | None = None
    alternatives: list[ExtractedValue] = []


class ExpectedRecord(ContractModel):
    """One expected record; `name` is read from the record name field's key in the file."""

    name: str
    found_in: list[ExpectedSource] = []
    serial_dilution_level: bool | None = None
    fields: dict[str, ExpectedField] = {}


class ExpectedExtraction(ContractModel):
    """The whole `expected_extraction.json`: expected records and excluded item names."""

    records: list[ExpectedRecord]
    excluded_items: list[str] = []


class SeededError(ContractModel):
    """A mistake planted into the extraction, and the verdict verification should give it.

    `section` says whether `field` is a loader field or a context attribute. `planted_status`
    `found` plants `planted_value`; `unclear` plants a wrongly unclear value (no value).
    """

    record: str
    section: FindingSection = "fields"
    field: str
    planted_status: Literal["found", "unclear"] = "found"
    planted_value: ExtractedValue | None = None
    expected_verdict: FieldVerdict

    @model_validator(mode="after")
    def check_value_matches_status(self) -> Self:
        """Require a value for a found plant and no value for an unclear one."""
        if self.planted_status == "found" and self.planted_value is None:
            raise ValueError("A seeded error planted as found needs a planted_value.")
        if self.planted_status == "unclear" and self.planted_value is not None:
            raise ValueError("A seeded error planted as unclear must leave planted_value out.")
        return self


class SeededErrors(ContractModel):
    """The whole `seeded_errors.json` (optional in a case)."""

    notes: str = ""
    errors: list[SeededError] = []
