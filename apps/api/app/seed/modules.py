"""Per-module synthetic seed data."""


async def seed_all() -> None:
    from app.seed.hr import seed_hr

    print(f"seed: hr {await seed_hr()}")
