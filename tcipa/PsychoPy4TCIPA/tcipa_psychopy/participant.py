from __future__ import annotations

from datetime import date

from .models import Participant


IDENTITY_TYPES = ("学生证", "身份证", "驾驶证", "士兵证", "护照")
GENDERS = ("男", "女", "其他")
INFECTION_OPTIONS = ("否", "是", "不详")
MIN_AGE = 6
MAX_AGE = 100


def chinese_identity_attributes(identity_number: str, experiment_date: date) -> tuple[int, str]:
    value = identity_number.strip().upper()
    if len(value) != 18 or not value[:17].isdigit() or value[-1] not in "0123456789X":
        raise ValueError("身份证号必须为 18 位，末位可为 X")
    try:
        birthday = date(int(value[6:10]), int(value[10:12]), int(value[12:14]))
    except ValueError as exc:
        raise ValueError("身份证号中的出生日期无效") from exc
    age = experiment_date.year - birthday.year - (
        (experiment_date.month, experiment_date.day) < (birthday.month, birthday.day)
    )
    if age < MIN_AGE or age > MAX_AGE:
        raise ValueError(f"年龄必须在 {MIN_AGE} 至 {MAX_AGE} 岁之间")
    return age, "男" if int(value[16]) % 2 else "女"


def validate_participant(participant: Participant, experiment_date: date | None = None) -> Participant:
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
