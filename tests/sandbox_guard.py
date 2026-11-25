"""Skip TestClient call chains, including fixtures, before any setup runs."""
import inspect
import pytest


def needs_client(func, seen=None):
    seen = set() if seen is None else seen
    if id(func) in seen:
        return False
    seen.add(id(func))
    try:
        source = inspect.getsource(func)
    except (TypeError, OSError):
        return False
    if 'TestClient' in source:
        return True
    code = getattr(func, '__code__', None)
    namespace = getattr(func, '__globals__', {})
    for name in code.co_names if code else ():
        other = namespace.get(name)
        if inspect.isfunction(other) and needs_client(other, seen):
            return True
    return False


def pytest_collection_modifyitems(items):
    for item in items:
        blocked = needs_client(getattr(item, 'obj', None))
        info = getattr(item, '_fixtureinfo', None)
        if info:
            blocked |= any(needs_client(definition.func) for definitions in info.name2fixturedefs.values() for definition in definitions)
        if blocked:
            item.add_marker(pytest.mark.skip(reason='Sandbox: TestClient execution prohibited'))
