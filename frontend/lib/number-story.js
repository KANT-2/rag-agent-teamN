import { glossary } from './glossary.js';
const count=value=>Number(value).toLocaleString('ko');
export function numberStory(key,value) {
  if(value==null)return '결과를 준비하고 있어요';
  if(key==='vectors')return `검색할 수 있는 조각 ${count(value)}개를 숫자로 바꿨어요`;
  if(key==='dimension')return `조각마다 숫자 ${count(value)}개로 뜻을 적어요`;
  if(key==='top_k')return `질문마다 후보 ${count(value)}개를 가져와요`;
  if(key==='chunks')return `찾기 좋은 조각 ${count(value)}개로 나눴어요`;
  if(key==='pages')return `문서 ${count(value)}쪽을 읽었어요`;
  return `${count(value)}개`;
}
export const numberTerm=key=>glossary(key==='vectors'||key==='dimension'?'embed':key==='chunks'?'chunking':key==='pages'?'parse':key);
