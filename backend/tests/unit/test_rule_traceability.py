"""Rule traceability: every active code-step rule in business_rules.md is named by a test.

Reads the test files without running them, so the check does not depend on which tests are chosen.
"""

import ast
from pathlib import Path

from app.config.bundle import ConfigBundle

TESTS_DIR = Path(__file__).resolve().parents[1]

# Steps that code implements; the other steps are model steps with their own tests
CODE_STEPS = ("Normalization", "Assembly", "Validation")

# The table column that holds a row's ID, e.g. SC-T01
ENTRY_COLUMN = "Entry"


def find_marked_rule_ids() -> set[str]:
    """Return every rule ID used in a `pytest.mark.rule("<ID>")` marker in the test files."""
    found: set[str] = set()
    for path in TESTS_DIR.rglob("test_*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            found.update(read_rule_ids(node))
    return found


def read_rule_ids(node: ast.AST) -> set[str]:
    """Return the rule IDs of one `mark.rule(...)` call, or none for any other node."""
    if not isinstance(node, ast.Call):
        return set()
    function = node.func
    if not isinstance(function, ast.Attribute) or function.attr != "rule":
        return set()
    if not isinstance(function.value, ast.Attribute) or function.value.attr != "mark":
        return set()
    return {
        argument.value
        for argument in node.args
        if isinstance(argument, ast.Constant) and isinstance(argument.value, str)
    }


def find_known_ids(bundle: ConfigBundle) -> set[str]:
    """Return every rule line ID and every table row ID (the Entry column) in business_rules.md."""
    rules = bundle.business_rules
    known = {rule.rule_id for rule in rules.all_rules()}
    tables = [
        *rules.general.tables,
        *rules.business.tables,
        *[table for owner in rules.owners() for table in owner.tables],
    ]
    known.update(row[ENTRY_COLUMN] for table in tables for row in table.rows if ENTRY_COLUMN in row)
    return known


def test_every_active_code_step_rule_is_named_by_a_test(bundle: ConfigBundle) -> None:
    """A rule tagged Normalization, Assembly or Validation and not Open needs a rule marker."""
    marked = find_marked_rule_ids()
    missing = sorted(
        rule.rule_id
        for step in CODE_STEPS
        for rule in bundle.business_rules.rules_for(step)
        if rule.rule_id not in marked
    )
    assert missing == [], (
        f"These active code-step rules have no `@pytest.mark.rule` test: {missing}. "
        "Add a test for each, marked with its rule ID."
    )


def test_rule_markers_name_rules_that_exist(bundle: ConfigBundle) -> None:
    """A marker with an ID that is not a rule or table row in business_rules.md is a typo."""
    unknown = sorted(find_marked_rule_ids() - find_known_ids(bundle))
    assert unknown == [], f"These rule markers match no rule in business_rules.md: {unknown}."
