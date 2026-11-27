"""Verify and share exactly a replay and its referenced assets; unrelated changes stay staged."""
import hashlib
import json
import shutil
from pathlib import Path
from app.replays.assets import Ref, verify
from app.replays.export import references
from app.records.share import _git, ShareError


def share(path: Path, *, remote='origin', push=True, allow_no_lfs=False):
    path = path.resolve()
    top = Path(_git(['rev-parse','--show-toplevel'], path.parent))
    raw = path.read_bytes(); rid = path.name.removesuffix('.replay.json')
    replay = json.loads(raw)
    if replay.get('schema') != 'brother-lab/replay@1' or hashlib.sha256(raw).hexdigest() != rid:
        raise ShareError('replay 파일명과 내용의 SHA-256이 다릅니다.')
    paths = [path.relative_to(top).as_posix()]
    for ref in references(replay):
        paths.append(verify(top, ref).relative_to(top).as_posix())
    if shutil.which('git-lfs') is None:
        raise ShareError('공유 실험 데이터에는 git-lfs가 필요합니다. git lfs install을 먼저 실행하세요.')
    import subprocess
    attrs = subprocess.run(['git','check-attr','--stdin','filter'], cwd=top, input='\n'.join(paths),
        capture_output=True, text=True, check=True).stdout.splitlines()
    if any(not row.endswith(': filter: lfs') for row in attrs):
        raise ShareError('.gitattributes에 experiment-data/** LFS 설정이 필요합니다.')
    branch = _git(['rev-parse','--abbrev-ref','HEAD'], top)
    if branch == 'HEAD':raise ShareError('브랜치를 선택한 뒤 공유하세요.')
    _git(['add','--',*paths], top)
    changed = bool(_git(['diff','--cached','--name-only','--',*paths], top))
    if changed:
        _git(['commit','-q','-m',f"Share replay: {replay['metadata']['title']}",'--',*paths],top)
    commit = _git(['rev-parse','HEAD'], top)
    if push:_git(['push','-q',remote,f'HEAD:refs/heads/{branch}'],top)
    return {'record_id':rid,'replay_id':rid,'branch':branch,'commit':commit,'committed':changed,'pushed':push}
