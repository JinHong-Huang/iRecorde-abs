import pytest

from tcipa_psychopy.decisions import ideal_decision
from tcipa_psychopy.models import RowRule


RULE = RowRule((1, 2), 8)


@pytest.mark.parametrize(
    ("current", "previous", "expected"),
    [(1, None, "N"), (3, None, "I"), (1, 8, "Y"), (2, 0, "N"), (3, 8, "I")],
)
def test_frozen_decision_truth_table(current, previous, expected):
    assert ideal_decision(current, previous, RULE) == expected


def legacy_decision(current, previous, targets, special):
    if previous == special and current in targets:
        return "Y"
    if current in targets:
        return "N"
    return "I"


def test_fixed_page_matches_the_legacy_decision_order():
    sequence = (1, 8, 2, 3, 2, 0, 1, 8, 2, 1)
    expected = [legacy_decision(value, sequence[index - 1] if index else None, RULE.targets, RULE.special)
                for index, value in enumerate(sequence)]
    actual = [ideal_decision(value, sequence[index - 1] if index else None, RULE)
              for index, value in enumerate(sequence)]
    assert actual == expected
