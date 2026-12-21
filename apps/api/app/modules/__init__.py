"""Department modules. ``register_all`` adds every module's tools to the registry once."""

_registered = False


def register_all() -> None:
    global _registered
    if _registered:
        return
    _registered = True
    from importlib import import_module

    for name in MODULES:
        import_module(f"app.modules.{name}.tools").register()


MODULES: list[str] = []
