"""Compress JSON read responses; source PDFs, page images and byte ranges retain their exact representation."""
from starlette.middleware.gzip import GZipMiddleware


class ApiReadCompression:
    def __init__(self, app):
        self.app = app
        self.compressed = GZipMiddleware(app, minimum_size=1024, compresslevel=4)

    async def __call__(self, scope, receive, send):
        path = scope.get('path', '')
        binary = path.endswith(('/original', '/page-image')) or '/files/' in path or '/assets/' in path
        ranged = any(name.lower() == b'range' for name, _ in scope.get('headers', ()))
        json_read = (scope['type'] == 'http' and scope.get('method') == 'GET'
                     and path.startswith(('/api/replays', '/api/records', '/api/jobs')))
        await (self.compressed if json_read and not binary and not ranged else self.app)(scope, receive, send)
