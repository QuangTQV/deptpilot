# ruff: noqa: S311  (seeded RNG for reproducible synthetic data, not security)
"""Synthetic purchase orders with receipts and the invoices billed against them.

Suppliers do not copy item names: they abbreviate, drop accents, reorder or drop words and add
their own codes. Orders also contain look-alikes (A4 / A3, 70 / 80 gsm) that must not be mixed up.

Two catalogues: ``DEV`` was looked at while the matcher was written; ``HELD_OUT`` was not, and the
report scores it separately. Ground truth is the intended order line and the planted errors.
"""

import random
from dataclasses import dataclass, field

from app.modules.accounting.matching import (
    PO_ITEM_UNMATCHED,
    PO_PRICE_OVER,
    PO_QTY_OVER_RECEIVED,
)

Family = list[tuple[str, list[str], int]]  # order name, names suppliers print, unit price

DEV: list[Family] = [
    [
        (
            "Giấy in A4 Double A 70gsm",
            ["Giay A4 Double A 70 gsm", "Giấy Double A A4-70gsm"],
            85_000,
        ),
        (
            "Giấy in A4 Double A 80gsm",
            ["Giay A4 Double A 80 gsm", "Giấy Double A A4-80gsm"],
            97_000,
        ),
        (
            "Giấy in A3 Double A 70gsm",
            ["Giay A3 Double A 70 gsm", "Giấy Double A A3-70gsm"],
            172_000,
        ),
    ],
    [
        ("Mực in HP 107A đen", ["Hộp mực HP 107A", "Muc in laser HP107A Black"], 1_250_000),
        ("Mực in HP 136A đen", ["Hộp mực HP 136A", "Muc in laser HP136A Black"], 1_480_000),
    ],
    [("Bút bi Thiên Long TL-027 xanh", ["But bi TL027 xanh", "Bút Thiên Long 027 (xanh)"], 4_500)],
    [
        (
            "Bàn phím không dây Logitech K380",
            ["BP KD Logitech K380", "Ban phim Logitech K380"],
            780_000,
        )
    ],
    [("Dịch vụ vệ sinh văn phòng tháng", ["DV VS VP", "Phi ve sinh van phong"], 3_500_000)],
    [("Ghế xoay văn phòng lưng lưới", ["Ghe luoi xoay VP", "Ghế xoay lưng lưới"], 2_300_000)],
]
HELD_OUT: list[Family] = [
    [
        (
            "Cáp mạng Cat6 UTP 305m",
            ["Day cap mang CAT6 UTP cuon 305 m", "Cáp UTP Cat6 (305m)"],
            2_650_000,
        ),
        (
            "Cáp mạng Cat5e UTP 305m",
            ["Day cap mang CAT5E UTP cuon 305 m", "Cáp UTP Cat5e (305m)"],
            1_850_000,
        ),
    ],
    [
        (
            "Nước khoáng Lavie 500ml thùng 24 chai",
            ["Lavie 500 ml (24c)", "Nuoc Lavie chai 500ml"],
            98_000,
        ),
        (
            "Nước khoáng Lavie 350ml thùng 24 chai",
            ["Lavie 350 ml (24c)", "Nuoc Lavie chai 350ml"],
            86_000,
        ),
    ],
    [
        (
            "Ổ cứng SSD Samsung 980 500GB",
            ["SSD SS 980 500 GB", "O cung Samsung 980 500GB NVMe"],
            1_390_000,
        ),
        (
            "Ổ cứng SSD Samsung 980 1TB",
            ["SSD SS 980 1 TB", "O cung Samsung 980 1TB NVMe"],
            2_290_000,
        ),
    ],
    [
        (
            "Màn hình Dell P2422H 24 inch",
            ["LCD Dell P2422H", "Man hinh may tinh Dell 24 P2422H"],
            4_900_000,
        )
    ],
    [
        (
            "Khẩu trang y tế 4 lớp hộp 50 cái",
            ["Khau trang YT 4 lop (hop 50)", "Khẩu trang 4 lớp"],
            35_000,
        )
    ],
    [("Băng keo trong 48mm 100 yard", ["BK trong 48 mm", "Bang dinh trong 48mm x 100y"], 14_000)],
    [
        (
            "Bảo trì điều hòa định kỳ",
            ["Bao duong may lanh dinh ky", "Phí bảo trì ĐH định kỳ"],
            450_000,
        )
    ],
]
OFF_ORDER = [
    ("Phí vận chuyển nhanh", 150_000),
    ("Máy hủy tài liệu Silicon PS-812C", 3_200_000),
    ("Phu phi lap dat", 500_000),
]


@dataclass
class Item:
    description: str
    quantity: int
    unit_price: int
    truth: int | None  # index of the order line, None = not on the order
    errors: list[str] = field(default_factory=list)
    overcharge: int = 0


@dataclass
class Case:
    order: list[tuple[str, int, int]]  # description, quantity, unit price
    received: list[int]
    invoice: list[Item]


def build(n: int, seed: int, catalogue: list[Family]) -> list[Case]:
    rng = random.Random(seed)
    cases = []
    for _ in range(n):
        families = rng.sample(catalogue, rng.randint(2, min(4, len(catalogue))))
        items = [item for family in families for item in family]
        rng.shuffle(items)
        items = items[: rng.randint(2, 6)]
        order = [(name, rng.randint(2, 20), price) for name, _, price in items]
        received = [q if rng.random() < 0.8 else rng.randint(1, q) for _, q, _ in order]
        billed = []
        for i, (name, variants, price) in enumerate(items):
            text = rng.choice([name, *variants, *variants])
            item = Item(text, received[i], price, i)
            draw = rng.random()
            if draw < 0.10:
                item.unit_price = price + max(1_000, round(price * rng.uniform(0.03, 0.2), -2))
                item.errors.append(PO_PRICE_OVER)
                item.overcharge = int(item.quantity * (item.unit_price - price))
            elif draw < 0.20:
                extra = rng.randint(1, 5)
                item.quantity += extra
                item.errors.append(PO_QTY_OVER_RECEIVED)
                item.overcharge = extra * price
            item.unit_price = int(item.unit_price)
            billed.append(item)
        if rng.random() < 0.12:
            text, price = rng.choice(OFF_ORDER)
            billed.append(Item(text, 1, price, None, [PO_ITEM_UNMATCHED], price))
        rng.shuffle(billed)
        cases.append(Case(order, received, billed))
    return cases
