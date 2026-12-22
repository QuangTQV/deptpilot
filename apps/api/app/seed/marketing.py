"""Synthetic brand guide for the MARKETING department (retrieved by ``draft_post``)."""

from sqlalchemy import select

from app.db.session import get_sessionmaker
from app.modules.marketing.service import marketing_department_id
from app.rag import service as rag
from app.rag.chunking import parse
from app.rag.models import Document

KEY = "brand-guide.md"
BODY = """---
title: Hướng dẫn thương hiệu DeptPilot
topic: brand
---
# Giọng văn
Thân thiện, rõ ràng, ngắn gọn. Xưng "chúng tôi", gọi khách hàng là "bạn".

# Tên sản phẩm
Luôn viết đúng "DeptPilot" (D và P viết hoa).

# Không được dùng
Các so sánh tuyệt đối như "số 1", "tốt nhất", "duy nhất", "rẻ nhất", "cam kết 100%".

# Số liệu
Mọi con số phần trăm phải kèm câu: "Kết quả có thể khác nhau tuỳ theo từng trường hợp."

# Email
Cuối email luôn có dòng "Hủy đăng ký nhận tin".
"""


async def seed_marketing() -> dict[str, int]:
    dept = await marketing_department_id()
    async with get_sessionmaker()() as session:
        exists = await session.scalar(
            select(Document.id).where(Document.department_id == dept, Document.source_key == KEY)
        )
    if exists:
        return {"documents": 0}
    document = await rag.ingest(
        department_id=dept,
        title="Hướng dẫn thương hiệu DeptPilot",
        topic="brand",
        source_key=KEY,
        parsed=parse(KEY, BODY.encode()),
    )
    await rag.activate(document.id)
    return {"documents": 1}
