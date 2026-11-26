import { Field, FieldNote, Select } from '../../components/form.jsx';
import { SearchInput } from '../../components/SearchInput.jsx';
import { Status } from '../../components/ui.jsx';
import { api } from '../../lib/api.js';
import { creatorLabel, fmtTime } from '../../lib/format.js';
import { useAsync } from '../../lib/hooks.js';
import { useSearchQuery } from '../../lib/search.js';
import { useWorkList } from '../workbench/work-hooks.js';

/** 팀 작업을 이름, 문서, 작성자로 찾고, 검색 결과 밖의 선택도 유지한다. */
export function WorkSelect({ value, onChange }) {
  const search = useSearchQuery({ syncURL: false });
  const list = useWorkList(true, search.query);
  const selected = useAsync(signal => api(`/rag-work/${encodeURIComponent(value)}`, { signal }),
    [value], { enabled: Boolean(value), keep: false });
  const rows = list.data || [];
  const work = selected.data;
  const choices = work && !rows.some(row => row.work_id === work.work_id) ? [work, ...rows] : rows;
  return <div className="form-stack">
    <Field label="단계별 작업 찾기" htmlFor="exp-new-work-search">
      <SearchInput id="exp-new-work-search" search={search} placeholder="작업 이름, 문서명 또는 작성자" />
    </Field>
    <Field label="기준 작업" htmlFor="exp-new-work">
      <Select id="exp-new-work" value={value || ''} onChange={event => onChange(event.target.value)}>
        <option value="">작업을 고르세요</option>
        {value && !choices.some(row => row.work_id === value) && <option value={value}>선택한 작업 확인 중</option>}
        {choices.map(row => <option key={row.work_id} value={row.work_id}>
          {row.name}  {creatorLabel(row)}  {(row.source_files || [row.source_file]).join(', ')}  {fmtTime(row.updated_at)}  {row.completed.includes('embed') ? '색인 완료' : '설정만 사용'}
        </option>)}
      </Select>
    </Field>
    <Status loading={list.loading || selected.loading} error={list.error || selected.error} />
    {!list.loading && list.data && !rows.length && <FieldNote>{search.query ? '일치하는 작업이 없어요. 다른 이름이나 문서명으로 찾아보세요.' : '저장된 단계별 작업이 없어요.'}</FieldNote>}
    {work && <p className="notice">{work.completed.includes('embed')
      ? '이 작업의 문서와 설정을 A로 가져와요. 저장된 파싱, 청킹, 임베딩 결과를 다시 계산하지 않고 사용해요.'
      : '이 작업은 색인을 아직 완료하지 않았어요. 설정과 문서를 가져와 파싱, 청킹, 임베딩을 준비해요. 저장된 결과를 쓰려면 작업에서 검색용 변환, 색인을 먼저 완료하세요.'}</p>}
  </div>;
}
