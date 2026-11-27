"""HTTP client using the existing Google browser session (RAG_LAB_SESSION_FILE).
Records themselves are shared through git; the server only indexes what was pushed."""
from __future__ import annotations

import os
from typing import Any

import httpx

from app.api.http import secure_url


class LabError(RuntimeError):
    pass


class LabClient:
    def __init__(self, url: str | None = None, *, session_file: str | None = None, timeout: float = 600,
                 transport: httpx.BaseTransport | None = None):
        url = (url or os.getenv("RAG_LAB_URL", "")).rstrip("/")
        if not url:
            raise LabError("RAG_LAB_URL 에 실험실 주소를 지정하세요 (예: https://lab.example.com).")
        parts = secure_url(url)
        if parts is None or parts.path not in {"", "/"}:
            raise LabError("RAG_LAB_URL 은 경로 없는 HTTPS 주소여야 합니다 (내 컴퓨터는 http://localhost:포트).")
        session_file = os.getenv("RAG_LAB_SESSION_FILE", "") if session_file is None else session_file
        headers = {"Origin": url}
        if session_file:
            from app.records.browser_session import load
            try:
                headers["Cookie"] = load(session_file, url)
            except ValueError as exc:
                raise LabError(str(exc)) from None
        def same_server(request):
            if request.url.scheme != parts.scheme or request.url.netloc.decode() != parts.netloc:
                raise LabError("로그인 세션은 지정한 실험실 서버에만 보낼 수 있습니다.")
        self.url = url
        self.http = httpx.Client(base_url=url + "/api", headers=headers, timeout=timeout,
                                 follow_redirects=False, trust_env=False, transport=transport, event_hooks={"request": [same_server]})

    def _call(self, method: str, path: str, **kwargs: Any) -> Any:
        response = self.http.request(method, path, **kwargs)
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail")
            except ValueError:
                detail = response.text[:300]
            if response.status_code == 401:
                detail = str(detail) + " 브라우저에 로그인한 뒤 python -m lab login으로 만료 전 세션을 연결하세요."
            raise LabError(f"{response.status_code} {detail}")
        return None if response.status_code == 204 else response.json()

    def sync(self, publication: dict | None = None) -> dict[str, Any]:
        return self._call("POST", "/records/sync", **({"json": publication} if publication else {}))

    def list(self, **params: Any) -> dict[str, Any]:
        return self._call("GET", "/records", params={k: v for k, v in params.items() if v not in (None, "")})

    def show(self, record_id: str) -> dict[str, Any]:
        return self._call("GET", f"/records/{record_id}")

    def compare(self, a: str, b: str) -> dict[str, Any]:
        return self._call("GET", "/records/compare", params={"a": a, "b": b})

    def rows(self, record_id: str, path: str, offset: int = 0, limit: int = 50) -> dict[str, Any]:
        return self._call("GET", f"/records/{record_id}/rows", params={"path": path, "offset": offset, "limit": limit})

    def reproduce(self, record_id: str, tolerance: float | None = None,
                  openai_api_key: str | None = None) -> dict[str, Any]:
        body = {} if tolerance is None else {"tolerance": tolerance}
        headers = {"X-OpenAI-API-Key": openai_api_key} if openai_api_key else {}
        if not headers:
            plan = self._call("GET", f"/records/{record_id}/reproduction-plan")
            if plan.get("requires_openai"):
                headers["X-Use-Saved-OpenAI-Key"] = "1"
        return self._call("POST", f"/records/{record_id}/reproduce", json=body, headers=headers)

    def run(self, body: dict[str, Any], openai_api_key: str | None = None) -> dict[str, Any]:
        headers = {"X-OpenAI-API-Key": openai_api_key} if openai_api_key else {}
        if not headers:
            from app.config import PipelineConfig
            from app.records.execution_keys import requires_openai
            if requires_openai(PipelineConfig.from_yaml_str(body["config_yaml"]), body.get("generate", True),
                               prebuilt=bool(body.get("replay"))):
                headers["X-Use-Saved-OpenAI-Key"] = "1"
        return self._call("POST", "/records/run", json=body, headers=headers)

    def wait_run(self, job_id: str, progress=lambda message: None, *, timeout: float = 21600,
                 poll_seconds: float = 2) -> dict[str, Any]:
        import time
        deadline, previous = time.monotonic() + timeout, None
        while time.monotonic() < deadline:
            job = self._call("GET", f"/records/runs/{job_id}")
            message = (job.get("progress") or {}).get("message")
            if message and message != previous:
                progress(message)
                previous = message
            if job["status"] == "done":
                return job["result"]
            if job["status"] in {"failed", "cancelled"}:
                raise LabError(job.get("error") or f"서버 실험이 {job['status']} 상태로 끝났습니다.")
            time.sleep(poll_seconds)
        raise LabError(f"서버 실험 대기 시간이 초과되었습니다. 작업 ID: {job_id}")

    def download_run(self, job_id: str, out):
        import tempfile
        from pathlib import Path
        from app.records.files import verify
        from app.records.schema import Manifest
        job = self._call('GET', f'/records/runs/{job_id}')
        if (job.get('result') or {}).get('replay_id'):
            return self.download_replay(job_id, job['result']['replay_id'], out)
        manifest_data = self._call("GET", f"/records/runs/{job_id}/files/record.json")
        manifest = Manifest.model_validate(manifest_data)
        out = Path(out)
        out.mkdir(parents=True, exist_ok=True)
        destination = out / manifest.record_id
        if destination.exists():
            raise FileExistsError(f"기록 디렉터리가 이미 있습니다: {destination}")
        with tempfile.TemporaryDirectory(prefix=".download-", dir=out) as work:
            root = Path(work) / manifest.record_id
            root.mkdir()
            for path in manifest.files:
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                with self.http.stream("GET", f"/records/runs/{job_id}/files/{path}") as response:
                    if response.status_code != 200:
                        raise LabError(f"기록 파일을 받지 못했습니다: {path} ({response.status_code})")
                    with target.open("wb") as file:
                        for chunk in response.iter_bytes():
                            file.write(chunk)
            import json
            (root / "record.json").write_text(json.dumps(manifest_data, ensure_ascii=False, indent=2) + "\n")
            verify(root)
            root.rename(destination)
        return destination

    def download_replay(self, job_id: str, replay_id: str, out):
        import hashlib
        import json
        import os
        import tempfile
        from pathlib import Path
        from app.replays.assets import Ref, verify
        from app.replays.export import references
        root = Path(out)
        root.mkdir(parents=True, exist_ok=True)
        manifest_path = f'experiment-data/replay/{replay_id}.replay.json'
        response = self.http.get(f'/records/runs/{job_id}/files/{manifest_path}')
        if response.status_code != 200:
            raise LabError('replay 참조를 받지 못했습니다.')
        raw = response.content
        if hashlib.sha256(raw).hexdigest() != replay_id:
            raise LabError('replay 내용의 SHA-256이 다릅니다.')
        replay = json.loads(raw)
        for ref in references(replay):
            parsed = Ref.model_validate(ref)
            target = root / parsed.path
            if target.exists():
                verify(root, ref)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as file:
                temporary = Path(file.name)
                try:
                    with self.http.stream('GET', f'/records/runs/{job_id}/files/{parsed.path}') as response:
                        if response.status_code != 200:raise LabError(f'공유 자산 다운로드 실패: {parsed.path}')
                        digest, size = hashlib.sha256(), 0
                        for chunk in response.iter_bytes():
                            file.write(chunk); digest.update(chunk); size += len(chunk)
                    file.close()
                    if digest.hexdigest() != parsed.id or size != parsed.bytes:
                        raise LabError(f'공유 자산 SHA-256 불일치: {parsed.path}')
                    os.replace(temporary, target)
                finally:
                    temporary.unlink(missing_ok=True)
        destination = root / manifest_path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(raw)
        return destination
