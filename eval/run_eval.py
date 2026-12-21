"""One command for every evaluation: ``make eval`` → ``eval/reports/report.md``.

Runs offline by default (FakeProvider + FakeEmbedding) against a scratch PostgreSQL
database ``<db>_eval`` that is dropped and recreated each run. Each area writes its own
section; the report states dataset sizes, seeds, and the provider/embedding actually used.
Numbers in the README must come from this report.
"""

import argparse
import asyncio
import importlib
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API = ROOT / "apps" / "api"
sys.path[:0] = [str(API), str(ROOT)]
REPORTS = ROOT / "eval" / "reports"
AREAS = ["hr_rag", "invoices", "marketing", "security"]


async def prepare_database() -> None:
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    url = os.environ["DATABASE_URL"]
    base, name = url.rsplit("/", 1)
    engine = create_async_engine(base + "/postgres", isolation_level="AUTOCOMMIT")
    async with engine.connect() as conn:
        await conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        await conn.execute(text(f'CREATE DATABASE "{name}"'))
    await engine.dispose()

    from alembic import command
    from alembic.config import Config

    cfg = Config(str(API / "alembic.ini"))
    cfg.set_main_option("script_location", str(API / "alembic"))
    await asyncio.to_thread(command.upgrade, cfg, "head")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", choices=AREAS, action="append")
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()

    base_url = os.environ.get("EVAL_DATABASE_URL") or os.environ["DATABASE_URL"]
    if not base_url.endswith("_eval"):
        base_url += "_eval"
    os.environ["DATABASE_URL"] = base_url
    # NullPool (each area runs its own event loop) and in-memory object storage.
    os.environ["APP_ENV"] = "test"
    os.environ.setdefault("LLM_PROVIDER_CHAIN", "fake")
    if not os.environ.get("FIELD_ENCRYPTION_KEY"):
        from cryptography.fernet import Fernet

        os.environ["FIELD_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
    os.environ.setdefault("CODE_HMAC_KEY", "eval-only-hmac-key")

    asyncio.run(prepare_database())
    REPORTS.mkdir(parents=True, exist_ok=True)
    sections = []
    for area in args.only or AREAS:
        module = importlib.import_module(f"eval.areas.{area}")
        if not getattr(module, "AVAILABLE", True):
            continue
        started = time.perf_counter()
        section: str = module.run(seed=args.seed)
        elapsed = time.perf_counter() - started
        (REPORTS / f"{area}.md").write_text(section, encoding="utf-8")
        sections.append(section.rstrip() + f"\n\n_Run time: {elapsed:.1f} s._\n")
        print(f"eval: {area} done in {elapsed:.1f} s")

    header = (
        "# DeptPilot evaluation report\n\n"
        f"Generated {datetime.now(UTC):%Y-%m-%d %H:%M} UTC by `make eval` "
        f"(seed {args.seed}). Provider chain: `{os.environ['LLM_PROVIDER_CHAIN']}`.\n\n"
        "Offline mode uses `FakeProvider` (deterministic rules, no model) and `FakeEmbedding` "
        "(hashed word features). Those numbers measure the pipeline, not a model; rerun with a "
        "real provider configured to measure model quality.\n"
    )
    (REPORTS / "report.md").write_text(header + "\n" + "\n".join(sections), encoding="utf-8")
    print(f"eval: wrote {REPORTS / 'report.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
