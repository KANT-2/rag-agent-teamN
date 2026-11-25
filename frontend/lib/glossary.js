/** 화면 어휘의 단일 출처. key는 실제 workbench 단계 키예요. */
const entry = (key, plain, term, what, analogy, effect) => ({ key, plain, term, what, analogy, effect });
export const GLOSSARY = [
  entry('parse', '문서 읽기', '파싱', 'PDF에서 글과 표를 꺼내요.', '책을 펼쳐 필요한 글을 옮겨 적는 단계예요.', '읽는 방법을 바꾸면 표와 문장의 모양이 달라져요.'),
  entry('chunking', '조각 나누기', '청킹', '긴 글을 찾기 좋은 크기로 잘라요.', '책에 작은 메모지를 붙이는 것과 같아요.', '작게 나누면 정확히 찾기 쉽고, 크게 나누면 앞뒤 내용을 함께 볼 수 있어요.'),
  entry('embed', '검색용 변환·색인', '문서 임베딩·색인', '조각을 뜻이 비슷하면 가까워지는 숫자로 바꿔 모아 둬요.', '뜻에 따라 책을 꽂는 책장이에요.', '변환 모델을 바꾸면 뜻이 비슷하다고 판단하는 기준과 시간이 달라져요.'),
  entry('query', '질문 다듬기', '질문 처리', '질문을 찾기 쉽게 정리해요.', '도서관에 물어볼 말을 정리해요.', '질문 속 단어를 정리하면 찾는 조각이 달라져요.'),
  entry('query_embedding', '질문 변환', '질문 임베딩', '질문도 같은 방식의 숫자로 바꿔요.', '문서와 질문을 같은 지도에 올려요.', '문서와 같은 변환 모델을 써야 뜻을 비교할 수 있어요.'),
  entry('dense', '뜻으로 찾기', '벡터 검색', '뜻이 가까운 조각을 골라요.', '표현이 달라도 같은 뜻의 책을 찾아요.', '후보를 늘리면 빠뜨리는 게 줄지만 느려져요.'),
  entry('bm25', '단어로 찾기', 'BM25 검색', '같은 단어가 많이 들어간 조각을 골라요.', '책 뒤의 낱말 찾아보기와 같아요.', '모델명이나 오류 코드처럼 정확한 단어를 찾는 데 도움이 돼요.'),
  entry('fusion', '결과 합치기', '결과 융합(RRF)', '두 방법의 순위를 합쳐요.', '두 사람의 추천 목록을 하나로 모아요.', '가중치를 바꾸면 더 믿을 검색 방법을 정할 수 있어요.'),
  entry('rerank', '다시 순위 매기기', '재정렬', '고른 조각을 더 꼼꼼히 비교해 순서를 바꿔요.', '후보 책을 한 번 더 펼쳐 확인해요.', '답에 맞는 조각이 앞에 오기 쉽지만 시간이 더 걸려요.'),
  entry('context', '근거 모으기', '문맥 구성', '답에 쓸 조각을 정해 묶어요.', '답을 쓰기 전에 참고 메모를 모아요.', '근거를 늘리면 더 많은 내용을 읽지만 비용과 시간이 늘어요.'),
  entry('prompt', '지시문 쓰기', '프롬프트 작성', '모델에게 줄 지시와 근거를 한 글로 만들어요.', '답을 써 줄 사람에게 작업 안내서를 줘요.', '지시를 바꾸면 답의 형식과 근거를 쓰는 방식이 달라져요.'),
  entry('generation', '답 쓰기', '답변 생성', '모델이 근거만 보고 답을 써요.', '모아 둔 메모를 보고 답장을 써요.', '모델을 바꾸면 답의 표현과 속도, 비용이 달라져요.'),
  entry('validation', '근거 확인', '인용 검증', '답에 적힌 쪽수가 실제 근거와 맞는지 봐요.', '답장의 참고 쪽수를 다시 펼쳐 봐요.', '확인 방법을 바꾸면 잘못된 쪽수를 잡아내는 기준이 달라져요.'),
  entry('dataset', '채점할 질문 모음', '평가셋', '정답 쪽수가 정해진 질문 모음이에요.', '정답지가 있는 작은 시험이에요.', '같은 질문으로 비교해야 설정 차이를 알 수 있어요.'),
  entry('hit5', '5위 안에 정답을 찾은 비율', 'Hit@5', '앞에서 다섯 조각 안에 정답 쪽이 있는 질문의 비율이에요.', '다섯 번의 추천 안에 정답 책을 찾았는지 봐요.', '높을수록 정답 쪽을 빠뜨리는 질문이 적어요.'),
  entry('mrr10', '정답을 앞에 놓은 점수', 'MRR@10', '열 조각 안에서 첫 정답이 얼마나 앞에 있는지 봐요.', '정답 책을 첫 번째로 추천하면 가장 높은 점수예요.', '높을수록 정답 쪽이 앞 순위에 있어요.'),
  entry('index', '찾기 위해 모아 둔 조각', '색인(인덱스)', '문서 조각과 검색용 숫자를 모아 둔 결과예요.', '찾기 쉽게 정리한 책장이에요.', '문서나 변환 모델을 바꾸면 새로 준비해야 해요.'),
  entry('trace', '실행 기록', 'Trace', '각 단계의 입력과 결과, 걸린 시간을 보여 줘요.', '열차가 지나온 역을 적은 운행 일지예요.', '느리거나 멈춘 단계를 찾아 다시 고칠 수 있어요.'),
  entry('submission', '공식 제출', '공식 제출', '팀에서 쓸 설정을 골라 제출해요.', '연습을 마친 노선을 정식으로 열어요.', '제출한 설정으로 공식 질문에 답해요.'),
  entry('cache', '같은 계산 다시 쓰기', '캐시', '같은 입력의 중간 결과를 저장해 다시 써요.', '풀어 둔 메모를 다시 꺼내 써요.', '다시 실행할 때 시간을 줄일 수 있어요.'),
  entry('top_k', '먼저 고를 조각 수', '후보 수(top-k)', '다음 단계에 보낼 조각 수예요.', '검토할 책을 몇 권 꺼낼지 정해요.', '많을수록 빠뜨리는 게 줄지만 느려져요.'),
  entry('model', '뜻을 숫자로 바꾸는 모델', '임베딩 모델', '글의 뜻을 검색용 숫자로 바꾸는 도구예요.', '문서와 질문을 읽는 같은 번역기예요.', '문서와 질문에는 같은 모델을 써야 해요.'),
  entry('preset', '저장한 설정', '프리셋', '자주 쓸 설정에 이름을 붙여 저장해요.', '자주 가는 길을 즐겨찾기에 넣어요.', '다른 작업에서도 같은 설정을 바로 불러올 수 있어요.'),
  entry('retrieval', '찾아보기', '검색', '질문에 맞는 문서 조각을 찾아요.', '질문에 답할 책장을 찾아봐요.', '뜻과 단어를 함께 쓰면 찾는 근거가 달라져요.'),
  entry('question', '질문', '출발', '매뉴얼에 궁금한 내용을 물어봐요.', '답을 향해 출발하는 역이에요.', '모델명과 상황을 적으면 필요한 근거를 찾기 쉬워요.'),
  entry('arrival', '답변 도착', '실행 기록', '답과 근거, 지나온 단계를 확인해요.', '답을 만나는 도착역이에요.', '근거 쪽수를 열어 답을 확인할 수 있어요.'),
];
const aliases = { pdf:'parse', pdf_parsing:'parse', embedding:'embed', indexes:'embed', vector_indexing:'embed', query_processing:'query', dense_retrieval:'dense', bm25_retrieval:'bm25', rrf_fusion:'fusion', weighted_fusion:'fusion', reranking:'rerank', post:'rerank', context_assembly:'context', prompt_construction:'prompt', llm_generation:'generation', answer:'generation', citation_validation:'validation', build_index:'index', online:'question', offline:'index' };
export const glossary = (key) => GLOSSARY.find(item => item.key === (aliases[key] || key));
export const plain = (key) => glossary(key)?.plain || key;
export const explanation = (key) => { const item = glossary(key); return item ? `${item.term} · ${item.what} ${item.effect}` : ''; };
export const WORKFLOW_KEYS = ['parse','chunking','embed','query','query_embedding','dense','bm25','fusion','rerank','context','prompt','generation','validation'];
export const LINES = { prep: '준비 노선', question: '질문 노선', compare: '비교 노선' };
