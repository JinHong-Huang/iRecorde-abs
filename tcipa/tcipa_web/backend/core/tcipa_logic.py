from __future__ import annotations

import random
from datetime import date
from pathlib import Path
from typing import Optional

from .models import Participant, RowRule

IDENTITY_TYPES = ("学生证", "身份证", "驾驶证", "士兵证", "护照")
GENDERS = ("男", "女", "其他")
INFECTION_OPTIONS = ("否", "是", "不详")
MIN_AGE = 6
MAX_AGE = 100


class SequenceGenerationError(RuntimeError):
    pass


def ideal_decision(current: int, previous_in_row: Optional[int], rule: RowRule) -> str:
    """Return the frozen TCIPA decision without allowing cross-row references."""
    if current not in rule.targets:
        return "I"
    if previous_in_row == rule.special:
        return "Y"
    return "N"


def _kuiper_statistic(sequence: list[int], states: int) -> float:
    counts = [0] * states
    for value in sequence:
        counts[value] += 1
    cumulative = 0
    maximum_plus = maximum_minus = 0.0
    for index, count in enumerate(counts):
        cumulative += count
        observed = cumulative / len(sequence)
        expected = (index + 1) / states
        maximum_plus = max(maximum_plus, observed - expected)
        maximum_minus = max(maximum_minus, expected - observed)
    return (maximum_plus + maximum_minus) * len(sequence) ** 0.5


def generate_simulator_sequence(
    figure_count: int,
    length: int,
    rng: random.Random,
    max_attempts: int = 500,
    kuiper_limit: float = 1.75,
) -> tuple[int, ...]:
    """Generate the legacy FIG_NUM + 2 state stream and map its last two states to 8 and 9."""
    if figure_count not in (3, 4, 5, 6, 7, 8) or length <= 0 or max_attempts <= 0:
        raise ValueError("figure_count, length and max_attempts are invalid")
    states = figure_count + 2
    for _ in range(max_attempts):
        candidate = [rng.randrange(states) for _ in range(length)]
        if _kuiper_statistic(candidate, states) <= kuiper_limit:
            return tuple(
                value if value < figure_count else value + 8 - figure_count
                for value in candidate
            )
    raise SequenceGenerationError(
        f"No Kuiper-acceptable sequence after {max_attempts} attempts"
    )


def read_examine_sequence(path: Path, figure_count: int, length: int) -> tuple[int, ...]:
    if length <= 0:
        raise ValueError("length must be positive")
    try:
        values = [int(float(token)) for token in path.read_text(encoding="utf-8").split()]
    except OSError as error:
        raise SequenceGenerationError(f"Cannot read symbol table: {path}") from error
    allowed = set(range(figure_count)) | {8, 9}
    filtered = [value for value in values if value in allowed]
    if len(filtered) < length:
        raise SequenceGenerationError(
            f"Symbol table provides {len(filtered)} usable symbols; {length} are required"
        )
    return tuple(filtered[:length])


def chinese_identity_attributes(
    identity_number: str, experiment_date: date
) -> tuple[int, str]:
    value = identity_number.strip().upper()
    if len(value) != 18 or not value[:17].isdigit() or value[-1] not in "0123456789X":
        raise ValueError("身份证号必须为 18 位，末位可为 X")
    try:
        birthday = date(int(value[6:10]), int(value[10:12]), int(value[12:14]))
    except ValueError as exc:
        raise ValueError("身份证号中的出生日期无效") from exc
    age = (
        experiment_date.year
        - birthday.year
        - ((experiment_date.month, experiment_date.day) < (birthday.month, birthday.day))
    )
    if age < MIN_AGE or age > MAX_AGE:
        raise ValueError(f"年龄必须在 {MIN_AGE} 至 {MAX_AGE} 岁之间")
    return age, "男" if int(value[16]) % 2 else "女"


def validate_participant(
    participant: Participant, experiment_date: Optional[date] = None
) -> Participant:
    experiment_date = experiment_date or date.today()
    participant_id = participant.participant_id.strip()
    name = participant.name.strip()
    identity_type = participant.identity_type.strip()
    gender = participant.gender.strip()
    infection_history = participant.infection_history.strip()
    vision = participant.vision.strip()

    if not participant_id:
        raise ValueError("证件号不能为空")
    if not name:
        raise ValueError("姓名不能为空")
    if identity_type not in IDENTITY_TYPES:
        raise ValueError(f"证件类型必须是：{', '.join(IDENTITY_TYPES)}")
    if infection_history not in INFECTION_OPTIONS:
        raise ValueError(f"感染史必须是：{', '.join(INFECTION_OPTIONS)}")
    if not vision:
        raise ValueError("视力不能为空")

    age = participant.age
    if identity_type == "身份证":
        age, gender = chinese_identity_attributes(participant_id, experiment_date)
    else:
        if age is None or not MIN_AGE <= age <= MAX_AGE:
            raise ValueError(f"年龄必须在 {MIN_AGE} 至 {MAX_AGE} 岁之间")
        if gender not in GENDERS:
            raise ValueError(f"性别必须是：{', '.join(GENDERS)}")

    return Participant(
        participant_id=participant_id,
        name=name,
        age=age,
        gender=gender,
        identity_type=identity_type,
        infection_history=infection_history,
        vision=vision,
    )
