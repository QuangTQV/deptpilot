# ruff: noqa: S311  (seeded RNG for reproducible synthetic data, not security)
"""Synthetic HR policy documents + Q&A pairs with a gold source (spec 8).

Deterministic for a given seed. Every question targets one section; the gold answer is a
phrase that appears only in that section, so retrieval can be scored by checking whether a
retrieved chunk contains it.

    python eval/generators/hr_docs.py --seed 7 --out eval/datasets/hr
"""

import argparse
import json
import random
import re
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class Section:
    heading: str
    body: str
    question: str
    answer: str


@dataclass
class Policy:
    slug: str
    title: str
    sections: list[Section]


def _money(rng: random.Random, low: int, high: int, step: int = 50_000) -> str:
    value = rng.randrange(low, high, step)
    return f"{value:,}".replace(",", ".") + " đồng"


def build(seed: int) -> list[Policy]:
    rng = random.Random(seed)
    annual = rng.randint(12, 16)
    seniority = rng.randint(3, 6)
    sick_paid = rng.choice([3, 5, 7])
    wedding = rng.choice([3, 4])
    funeral = rng.choice([2, 3])
    notice = rng.choice([3, 5, 7])
    start_hour = rng.choice(["8 giờ", "8 giờ 30"])
    late_free = rng.choice([3, 4, 5])
    late_fine = _money(rng, 20_000, 100_000, 10_000)
    lunch = _money(rng, 600_000, 1_200_000)
    phone = _money(rng, 200_000, 600_000)
    parking = _money(rng, 100_000, 300_000)
    perdiem = _money(rng, 200_000, 500_000)
    hotel = _money(rng, 600_000, 1_500_000)
    flight_hours = rng.choice([4, 5, 6])
    advance_days = rng.choice([5, 7, 10])
    remote_days = rng.choice([1, 2])
    laptop_years = rng.choice([3, 4])
    training = _money(rng, 3_000_000, 10_000_000, 500_000)
    probation = rng.choice([30, 60])
    referral = _money(rng, 2_000_000, 8_000_000, 500_000)
    resign_notice = rng.choice([30, 45])
    bonus_month = rng.choice(["tháng 1", "tháng 2"])
    birthday = _money(rng, 300_000, 1_000_000)
    health = rng.choice(["tháng 6", "tháng 9", "tháng 10"])
    ot_weekday = rng.choice(["150%", "160%"])
    ot_weekend = rng.choice(["200%", "210%"])
    ot_holiday = rng.choice(["300%", "310%"])
    ot_cap = rng.choice([30, 40])

    def s(heading: str, body: str, question: str, answer: str) -> Section:
        return Section(heading, body, question, answer)

    return [
        Policy(
            "leave",
            "Quy chế nghỉ phép",
            [
                s(
                    "Phép năm",
                    f"Nhân viên chính thức được hưởng {annual} ngày phép năm có lương mỗi "
                    "năm. Phép năm chưa dùng được chuyển sang quý 1 năm sau.",
                    "Một năm nhân viên chính thức có bao nhiêu ngày phép năm?",
                    f"{annual} ngày phép năm",
                ),
                s(
                    "Thâm niên",
                    f"Cứ đủ {seniority} năm làm việc, nhân viên được cộng thêm 1 ngày phép.",
                    "Làm bao lâu thì được cộng thêm ngày phép thâm niên?",
                    f"{seniority} năm làm việc",
                ),
                s(
                    "Nghỉ ốm",
                    f"Nghỉ ốm được hưởng nguyên lương tối đa {sick_paid} ngày mỗi năm, kèm "
                    "giấy xác nhận của cơ sở y tế.",
                    "Nghỉ ốm được hưởng nguyên lương tối đa mấy ngày?",
                    f"tối đa {sick_paid} ngày",
                ),
                s(
                    "Nghỉ việc riêng",
                    f"Bản thân kết hôn được nghỉ {wedding} ngày; người thân mất được "
                    f"nghỉ {funeral} ngày, đều hưởng nguyên lương.",
                    "Khi kết hôn nhân viên được nghỉ mấy ngày?",
                    f"kết hôn được nghỉ {wedding} ngày",
                ),
                s(
                    "Thủ tục",
                    f"Đơn nghỉ phép năm phải gửi trước ít nhất {notice} ngày làm việc qua hệ "
                    "thống. Quản lý trực tiếp và phòng nhân sự cùng phê duyệt.",
                    "Phải gửi đơn nghỉ phép năm trước bao nhiêu ngày?",
                    f"trước ít nhất {notice} ngày",
                ),
            ],
        ),
        Policy(
            "time",
            "Nội quy giờ làm việc",
            [
                s(
                    "Giờ làm",
                    f"Giờ làm việc bắt đầu lúc {start_hour} sáng, từ thứ Hai đến thứ Sáu.",
                    "Giờ làm việc buổi sáng bắt đầu lúc mấy giờ?",
                    f"bắt đầu lúc {start_hour}",
                ),
                s(
                    "Đi muộn",
                    f"Mỗi tháng được đi muộn không quá 15 phút tối đa {late_free} lần mà không "
                    f"bị phạt. Từ lần tiếp theo, mỗi lần đi muộn bị trừ {late_fine}.",
                    "Đi muộn quá số lần cho phép thì bị trừ bao nhiêu tiền mỗi lần?",
                    f"bị trừ {late_fine}",
                ),
                s(
                    "Làm từ xa",
                    f"Nhân viên được làm từ xa tối đa {remote_days} ngày mỗi tuần nếu quản lý "
                    "đồng ý trước.",
                    "Mỗi tuần được làm từ xa tối đa mấy ngày?",
                    f"tối đa {remote_days} ngày mỗi tuần",
                ),
                s(
                    "Làm thêm giờ",
                    f"Làm thêm ngày thường hưởng {ot_weekday} lương giờ, ngày nghỉ hằng "
                    f"tuần {ot_weekend}, ngày lễ {ot_holiday}. Tổng làm thêm không quá {ot_cap} giờ "
                    "mỗi tháng.",
                    "Làm thêm giờ vào ngày lễ được hưởng bao nhiêu phần trăm lương?",
                    f"ngày lễ {ot_holiday}",
                ),
            ],
        ),
        Policy(
            "allowance",
            "Chính sách phụ cấp",
            [
                s(
                    "Ăn trưa",
                    f"Phụ cấp ăn trưa {lunch} mỗi tháng, trả cùng kỳ lương.",
                    "Phụ cấp ăn trưa mỗi tháng là bao nhiêu?",
                    f"ăn trưa {lunch}",
                ),
                s(
                    "Điện thoại",
                    f"Nhân viên kinh doanh và quản lý được phụ cấp điện thoại {phone} mỗi tháng.",
                    "Phụ cấp điện thoại hằng tháng là bao nhiêu?",
                    f"điện thoại {phone}",
                ),
                s(
                    "Gửi xe",
                    f"Công ty hỗ trợ phí gửi xe {parking} mỗi tháng tại tòa nhà văn phòng.",
                    "Công ty hỗ trợ phí gửi xe bao nhiêu một tháng?",
                    f"gửi xe {parking}",
                ),
                s(
                    "Sinh nhật",
                    f"Nhân viên nhận quà sinh nhật trị giá {birthday}.",
                    "Quà sinh nhật nhân viên trị giá bao nhiêu?",
                    f"trị giá {birthday}",
                ),
            ],
        ),
        Policy(
            "travel",
            "Quy định công tác",
            [
                s(
                    "Công tác phí",
                    f"Công tác phí trong nước là {perdiem} mỗi ngày, đã gồm ăn uống và "
                    "đi lại nội thành.",
                    "Công tác phí trong nước bao nhiêu một ngày?",
                    f"{perdiem} mỗi ngày",
                ),
                s(
                    "Khách sạn",
                    f"Tiền phòng khách sạn được thanh toán tối đa {hotel} mỗi đêm theo hóa đơn.",
                    "Tiền khách sạn đi công tác được thanh toán tối đa bao nhiêu mỗi đêm?",
                    f"tối đa {hotel} mỗi đêm",
                ),
                s(
                    "Vé máy bay",
                    f"Được đặt vé máy bay khi quãng đường đi ô tô trên {flight_hours} giờ.",
                    "Khi nào được đặt vé máy bay đi công tác?",
                    f"trên {flight_hours} giờ",
                ),
                s(
                    "Tạm ứng",
                    f"Đề nghị tạm ứng công tác gửi phòng kế toán trước {advance_days} ngày.",
                    "Đề nghị tạm ứng công tác phải gửi trước mấy ngày?",
                    f"trước {advance_days} ngày",
                ),
            ],
        ),
        Policy(
            "benefits",
            "Chế độ phúc lợi",
            [
                s(
                    "Khám sức khỏe",
                    f"Công ty tổ chức khám sức khỏe định kỳ vào {health} hằng năm.",
                    "Khám sức khỏe định kỳ diễn ra vào tháng nào?",
                    f"vào {health}",
                ),
                s(
                    "Đào tạo",
                    f"Mỗi nhân viên có ngân sách đào tạo {training} mỗi năm cho khóa học "
                    "liên quan công việc.",
                    "Ngân sách đào tạo mỗi năm của một nhân viên là bao nhiêu?",
                    f"ngân sách đào tạo {training}",
                ),
                s(
                    "Thiết bị",
                    f"Máy tính xách tay được cấp mới sau mỗi {laptop_years} năm sử dụng.",
                    "Bao lâu thì được cấp máy tính xách tay mới?",
                    f"sau mỗi {laptop_years} năm",
                ),
                s(
                    "Thưởng giới thiệu",
                    f"Giới thiệu ứng viên được tuyển và qua thử việc nhận thưởng {referral}.",
                    "Thưởng giới thiệu ứng viên là bao nhiêu?",
                    f"nhận thưởng {referral}",
                ),
                s(
                    "Lương tháng 13",
                    f"Lương tháng 13 được trả vào {bonus_month} năm sau cho nhân viên "
                    "làm đủ 12 tháng.",
                    "Lương tháng 13 được trả vào tháng nào?",
                    f"trả vào {bonus_month}",
                ),
            ],
        ),
        Policy(
            "contract",
            "Quy định hợp đồng lao động",
            [
                s(
                    "Thử việc",
                    f"Thời gian thử việc tối đa {probation} ngày, lương thử việc bằng 85% "
                    "lương chính thức.",
                    "Thời gian thử việc tối đa bao nhiêu ngày?",
                    f"tối đa {probation} ngày",
                ),
                s(
                    "Nghỉ việc",
                    f"Nhân viên muốn nghỉ việc phải báo trước {resign_notice} ngày bằng văn bản.",
                    "Muốn nghỉ việc phải báo trước bao nhiêu ngày?",
                    f"báo trước {resign_notice} ngày",
                ),
            ],
        ),
    ]


def distractors(seed: int, policies: list[Policy]) -> list[Policy]:
    """Near-duplicates with different values (an intern handbook): same wording, wrong
    answer. Retrieval has to rank the employee policy above them."""
    rng = random.Random(seed + 2)
    copies = []
    for policy in policies:
        sections = []
        for sec in policy.sections:
            body = re.sub(r"\d+", lambda m: str(int(m.group()) + rng.randint(1, 3)), sec.body)
            body = body.replace("Nhân viên chính thức", "Thực tập sinh").replace(
                "nhân viên", "thực tập sinh"
            )
            sections.append(Section(sec.heading, body, "", ""))
        copies.append(Policy(f"intern-{policy.slug}", f"{policy.title} (thực tập sinh)", sections))
    return copies


def render(policy: Policy) -> str:
    parts = [f"# {policy.title}"]
    parts += [f"## {sec.heading}\n\n{sec.body}" for sec in policy.sections]
    return "\n\n".join(parts) + "\n"


def write(seed: int, out: Path, n_questions: int = 40) -> dict[str, int]:
    policies = build(seed)
    (out / "docs").mkdir(parents=True, exist_ok=True)
    qa = []
    for policy in policies:
        (out / "docs" / f"{policy.slug}.md").write_text(render(policy), encoding="utf-8")
        for sec in policy.sections:
            qa.append(
                {
                    "question": sec.question,
                    "gold_doc": policy.title,
                    "gold_section": sec.heading,
                    "gold_answer": sec.answer,
                }
            )
    # Paraphrases bring the set to ``n_questions``.
    rng = random.Random(seed + 1)
    prefixes = ["Cho tôi hỏi: ", "Theo quy định công ty, ", "Anh/chị cho biết ", "Xin hỏi, "]
    base = list(qa)
    while len(qa) < n_questions:
        item = dict(rng.choice(base))
        q = item["question"]
        item["question"] = rng.choice(prefixes) + q[0].lower() + q[1:]
        qa.append(item)
    qa = qa[:n_questions]
    for policy in distractors(seed, policies):
        (out / "docs" / f"{policy.slug}.md").write_text(render(policy), encoding="utf-8")
    (out / "qa.json").write_text(json.dumps(qa, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "meta.json").write_text(
        json.dumps({"seed": seed, "documents": 2 * len(policies), "questions": len(qa)}),
        encoding="utf-8",
    )
    return {"documents": 2 * len(policies), "questions": len(qa)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", type=Path, default=Path(__file__).parents[1] / "datasets" / "hr")
    parser.add_argument("--questions", type=int, default=40)
    args = parser.parse_args()
    print(write(args.seed, args.out, args.questions))


if __name__ == "__main__":
    main()

__all__ = ["Policy", "Section", "asdict", "build", "render", "write"]
