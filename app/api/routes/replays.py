"""Replay API uses the same authorization and operations as the compatibility records API."""
from fastapi import APIRouter
from app.api.routes.records import router as record_router
router = APIRouter()
for route in record_router.routes:
    # Copy the route with its dependencies intact, changing only its public namespace.
    import copy
    item = copy.copy(route)
    item.path = route.path.replace('/records', '/replays', 1)
    from starlette.routing import compile_path
    item.path_regex, item.path_format, item.param_convertors = compile_path(item.path)
    router.routes.append(item)
