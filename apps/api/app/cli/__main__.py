"""Operator commands: ``python -m app.cli verify-audit-chain``."""

import asyncio
import sys

from app.core.audit import verify_chain
from app.db.session import get_sessionmaker


async def _verify() -> int:
    async with get_sessionmaker()() as session:
        report = await verify_chain(session)
    if report.ok:
        print(f"OK: audit chain intact ({report.checked} entries)")
        return 0
    print(f"BROKEN: first bad entry id={report.first_break_id} after {report.checked} good entries")
    return 1


def main(argv: list[str]) -> int:
    if argv[1:] == ["verify-audit-chain"]:
        return asyncio.run(_verify())
    print("usage: python -m app.cli verify-audit-chain", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
