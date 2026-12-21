"""Per-module synthetic seed data."""


async def seed_all() -> None:
    from app.seed.accounting import seed_accounting
    from app.seed.hr import seed_hr

    print(f"seed: hr {await seed_hr()}")
    print(f"seed: accounting {await seed_accounting()}")
