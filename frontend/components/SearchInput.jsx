import { TextInput } from './form.jsx';
import { Button } from './ui.jsx';
export function SearchInput({search,...props}) {
  return <div className="shared-search"><TextInput type="search" {...props} {...search.inputProps}/>{search.value && <button type="button" className="search-clear" aria-label="검색어 지우기" onClick={search.clear}>×</button>}</div>;
}
export function NoSearchResults({search}) {
  return <div className="empty-search"><p>검색 결과가 없어요. 다른 검색어로 찾아보세요.</p><Button onClick={search.clear}>검색어 지우기</Button></div>;
}
