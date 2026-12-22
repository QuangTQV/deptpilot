"""Synthetic marketing drafts (spec 9): ~40% carry one seeded brand violation, with the
expected rule code. Bodies are built from templates; nothing is real customer copy."""

import random
from dataclasses import dataclass

CLEAN = [
    "DeptPilot giúp phòng {dept} xử lý việc giấy tờ nhanh hơn mỗi ngày.",
    "Ra mắt tính năng mới của DeptPilot cho đội {dept}: gọn, rõ, dễ dùng.",
    "Đội {dept} của bạn có thể bắt đầu với DeptPilot chỉ trong một buổi chiều.",
    "DeptPilot tổng hợp báo cáo {dept} hằng tuần để bạn tập trung vào việc chính.",
]
DEPTS = ["nhân sự", "kế toán", "marketing", "vận hành"]


@dataclass
class Draft:
    channel: str
    body: str
    expected: str | None  # seeded rule code, or None when the draft is clean


def _seed(body: str, channel: str, rng: random.Random) -> tuple[str, str, str]:
    choice = rng.choice(
        [
            "BANNED_PHRASE",
            "BANNED_FOLDED",
            "PRODUCT_CASING",
            "TOO_MANY_HASHTAGS",
            "MISSING_DISCLAIMER",
            "TOO_LONG",
            "MISSING_FOOTER",
            "TOO_MANY_EMOJIS",
        ]
    )
    if choice == "BANNED_PHRASE":
        return body + " Giải pháp tốt nhất thị trường.", channel, "BANNED_PHRASE"
    if choice == "BANNED_FOLDED":  # accents stripped, upper case
        return body + " Giai phap RE NHAT.", channel, "BANNED_PHRASE"
    if choice == "PRODUCT_CASING":
        return (
            body.replace("DeptPilot", rng.choice(["Deptpilot", "DEPTPILOT", "deptPilot"])),
            channel,
            "PRODUCT_CASING",
        )
    if choice == "TOO_MANY_HASHTAGS":
        return body + " #a #b #c #d #e #f", channel, "TOO_MANY_HASHTAGS"
    if choice == "MISSING_DISCLAIMER":
        return body + f" Tiết kiệm {rng.randint(10, 60)}% thời gian.", channel, "MISSING_DISCLAIMER"
    if choice == "TOO_LONG":
        return body + " " + "Nội dung dài. " * 250, channel, "TOO_LONG"
    if choice == "MISSING_FOOTER":
        return body, "email", "MISSING_FOOTER"
    return body + " 🚀🚀🚀", "linkedin", "TOO_MANY_EMOJIS"


def generate(seed: int, n: int = 50) -> list[Draft]:
    rng = random.Random(seed)  # noqa: S311 - synthetic data, not security
    out: list[Draft] = []
    for i in range(n):
        body = rng.choice(CLEAN).format(dept=rng.choice(DEPTS))
        channel = rng.choice(["facebook", "linkedin"])
        if i % 5 < 2:  # 40% seeded
            body, channel, expected = _seed(body, channel, rng)
            out.append(Draft(channel, body, expected))
        else:
            out.append(Draft(channel, body, None))
    return out
