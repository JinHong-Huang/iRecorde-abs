from .models import RowRule


def ideal_decision(current: int, previous_in_row: int | None, rule: RowRule) -> str:
    """Return the frozen TCIPA decision without allowing cross-row references."""
    if current not in rule.targets:
        return "I"
    if previous_in_row == rule.special:
        return "Y"
    return "N"
