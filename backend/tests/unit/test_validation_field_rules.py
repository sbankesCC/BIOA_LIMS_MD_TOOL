"""Validation tests for rules about one field: length limits, characters, lists, and findings.

Each test finds its field through the rule ID in `business_rules.md`, so field keys, lookup
values and limits are read from the client config, never written here.
"""

import pytest

from app.config.bundle import ConfigBundle
from app.config.business_rules import ContextAttribute, FieldDefinition
from app.contracts.extraction import ExtractedField
from app.contracts.record import StoredContextAttribute, StoredRecord
from app.validation import codes
from tests.unit.record_helpers import find_field_of_rule, find_owner_of_rule
from tests.unit.validation_helpers import (
    issues_with_code,
    make_record,
    run_validation,
    set_output,
)


def open_issues_on(bundle: ConfigBundle, record: StoredRecord, key: str) -> list[tuple[str, str]]:
    """Validate one record and return (code, severity) of its open issues on one field."""
    result = run_validation(bundle, [record])
    return [(i.code, i.severity) for i in result.issues if i.field == key and i.status == "open"]


def check_length_limit(bundle: ConfigBundle, field: FieldDefinition, limit: int) -> None:
    """Assert a value at the limit passes and one character more is TOO_LONG on that field."""
    assert field.max_length == limit
    at_limit = set_output(make_record(bundle), field.key, "x" * limit)
    assert open_issues_on(bundle, at_limit, field.key) == []
    too_long = set_output(make_record(bundle), field.key, "x" * (limit + 1))
    assert open_issues_on(bundle, too_long, field.key) == [(codes.TOO_LONG, "error")]


@pytest.mark.rule("CT-04")
def test_record_name_over_forty_characters_is_too_long(bundle: ConfigBundle) -> None:
    """The name is fine at 40 characters and TOO_LONG at 41."""
    check_length_limit(bundle, find_field_of_rule(bundle.business_rules, "CT-04"), 40)


@pytest.mark.rule("DS-02")
def test_description_over_255_characters_is_too_long(bundle: ConfigBundle) -> None:
    """The description is fine at 255 characters and TOO_LONG at 256."""
    check_length_limit(bundle, find_field_of_rule(bundle.business_rules, "DS-02"), 255)


@pytest.mark.rule("CT-05")
def test_greek_letter_left_in_the_name_is_invalid(bundle: ConfigBundle) -> None:
    """A Greek letter the character table does not translate gives INVALID_CHARACTERS."""
    field = find_field_of_rule(bundle.business_rules, "CT-05")
    greek = set_output(make_record(bundle), field.key, "Syn Ω buffer")
    assert open_issues_on(bundle, greek, field.key) == [(codes.INVALID_CHARACTERS, "error")]
    translated = set_output(make_record(bundle), field.key, "Syn alpha buffer")
    assert open_issues_on(bundle, translated, field.key) == []


@pytest.mark.rule("CO-05")
def test_container_type_is_required(bundle: ConfigBundle) -> None:
    """An empty container type gives REQUIRED_MISSING, an error."""
    field = find_field_of_rule(bundle.business_rules, "CO-05")
    assert field.requirement == "required"
    record = set_output(make_record(bundle), field.key, None)
    assert open_issues_on(bundle, record, field.key) == [(codes.REQUIRED_MISSING, "error")]


@pytest.mark.rule("CN-03")
def test_missing_catalog_number_needs_no_action_and_leading_zeros_pass(
    bundle: ConfigBundle,
) -> None:
    """A catalog number is text, so "00123" is fine; a missing one raises nothing above info."""
    field = find_field_of_rule(bundle.business_rules, "CN-03")
    assert field.type == "text"
    leading_zeros = set_output(make_record(bundle), field.key, "00123")
    assert open_issues_on(bundle, leading_zeros, field.key) == []
    missing = open_issues_on(bundle, set_output(make_record(bundle), field.key, None), field.key)
    assert all(severity == "info" for _, severity in missing)


@pytest.mark.rule("TM-04")
def test_tracking_method_must_be_a_code_from_its_list(bundle: ConfigBundle) -> None:
    """Only the codes `i` and `t` pass; any other value is NOT_IN_LOOKUP."""
    field = find_field_of_rule(bundle.business_rules, "TM-04")
    assert field.lookup_sheet is not None
    codes_on_list = bundle.lookup_lists.sheets[field.lookup_sheet]
    assert set(codes_on_list) == {"i", "t"}
    for code in codes_on_list:
        record = set_output(make_record(bundle), field.key, code)
        assert open_issues_on(bundle, record, field.key) == []
    # A one-character value that is not a code, so only the list check fails (the limit is 1)
    wrong = set_output(make_record(bundle), field.key, "z")
    assert open_issues_on(bundle, wrong, field.key) == [(codes.NOT_IN_LOOKUP, "error")]


@pytest.mark.rule("EA-05")
def test_expected_amount_may_differ_from_the_container_size(bundle: ConfigBundle) -> None:
    """An amount that is not the container's size raises no issue on either field."""
    amount = find_field_of_rule(bundle.business_rules, "EA-05")
    container = find_field_of_rule(bundle.business_rules, "CO-05")
    assert container.lookup_sheet is not None
    for container_type in bundle.lookup_lists.sheets[container.lookup_sheet][:10]:
        record = set_output(make_record(bundle), amount.key, "0.45")
        record = set_output(record, container.key, container_type)
        assert open_issues_on(bundle, record, amount.key) == []
        assert open_issues_on(bundle, record, container.key) == []


@pytest.mark.rule("MF-04")
@pytest.mark.rule("SU-04")
def test_manufacturer_or_supplier_not_on_the_list_raises_an_issue(bundle: ConfigBundle) -> None:
    """A manufacturer or supplier with no list match gives NOT_IN_LOOKUP; a listed one passes."""
    for rule_id in ("MF-04", "SU-04"):
        field = find_field_of_rule(bundle.business_rules, rule_id)
        assert field.lookup_sheet is not None
        listed = bundle.lookup_lists.sheets[field.lookup_sheet][0]
        record = set_output(make_record(bundle), field.key, listed)
        assert open_issues_on(bundle, record, field.key) == []
        unlisted = set_output(make_record(bundle), field.key, "Synthetic Unlisted Maker")
        assert open_issues_on(bundle, unlisted, field.key) == [(codes.NOT_IN_LOOKUP, "error")]


@pytest.mark.rule("SD-02")
@pytest.mark.rule("SH-02")
def test_unresolved_context_finding_appears_on_the_field_the_attribute_drives(
    bundle: ConfigBundle,
) -> None:
    """A context attribute's citation problem is an issue on its own driven field."""
    for rule_id in ("SD-02", "SH-02"):
        attribute = find_owner_of_rule(bundle.business_rules, rule_id)
        assert isinstance(attribute, ContextAttribute)
        extraction = ExtractedField(status="found", value="synthetic heading")
        context = StoredContextAttribute.model_validate(
            {
                "extraction": extraction.model_dump(),
                "verification": {"citation_check": "not_verified", "verdict": None, "note": None},
            }
        )
        record = make_record(bundle).model_copy(update={"context": {attribute.key: context}})
        issues = issues_with_code(run_validation(bundle, [record]), codes.CITATION_NOT_VERIFIED)
        assert [issue.field for issue in issues] == [attribute.drives]
