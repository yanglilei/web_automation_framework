from importlib import import_module


def resolve_export(name, namespace, exports):
    """Resolve and cache a public package export on its first use."""
    package = namespace['__name__']
    module = exports.get(name)
    if module is None:
        raise AttributeError(f"module {package!r} has no attribute {name!r}")
    value = getattr(import_module(module, package), name)
    namespace[name] = value
    return value
