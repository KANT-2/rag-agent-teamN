/** 화면 어휘의 단일 출처. key는 실제 workbench 단계 키예요. */
const entry = (key, plain, term, what, analogy, effect) => ({ key, plain, term, what, analogy, effect });
export const GLOSSARY = [
  entry('jobs','작업 큐','작업 큐','실행 중이거나 멈춘 작업을 한곳에서 봐요.','기차의 출발과 도착을 보는 운행판이에요.','멈춘 역을 확인하고 설정을 고쳐 다시 출발할 수 있어요.'),
  entry('bearer','출입증 방식','Bearer','비밀 토큰이 있는 요청만 들어오게 해요.','제출한 답변기를 여는 출입증이에요.','Portal과 이 화면에 같은 토큰을 넣어야 연결돼요.'),
  entry('runner','평가 연결','Runner','Portal이 질문을 보내 답을 받는 연결이에요.','평가 질문이 들어오는 창구예요.','인증 토큰을 준비하면 허용된 요청만 받을 수 있어요.'),
  entry('commit_sha','배포 버전 번호','커밋 SHA','평가할 코드가 어느 버전인지 적은 값이에요.','평가할 책의 판 번호예요.','Portal에 그대로 복사하면 같은 코드를 평가할 수 있어요.'),
  entry('mmr','비슷한 조각 줄이기','다양성 재정렬(MMR)','같은 말이 반복된 조각을 줄이고 다른 근거도 남겨요.','비슷한 책만 고르지 않고 서로 다른 책을 챙겨요.','관련도와 다양성의 비중에 따라 남는 조각이 달라져요.'),
  entry('expand_parent','큰 조각까지 함께 보기','부모로 확장','찾은 작은 조각이 속한 큰 조각도 근거에 넣어요.','메모가 붙은 페이지 전체를 펼쳐요.','앞뒤 맥락이 늘지만 근거 길이도 늘어요.'),
  entry('expand_section','같은 절까지 함께 보기','섹션으로 확장','찾은 내용이 속한 절의 글을 함께 모아요.','같은 소제목 아래의 글을 펼쳐요.','문맥이 늘지만 다른 근거가 들어갈 자리가 줄 수 있어요.'),
  entry('expand_neighbors','앞뒤 조각 함께 보기','이웃으로 확장','찾은 조각 바로 앞뒤의 글도 모아요.','메모의 앞장과 뒷장도 함께 읽어요.','끊긴 설명을 이어 읽지만 근거 길이가 늘어요.'),
  entry('clause_coverage','질문의 여러 조건 챙기기','절별 근거 후보 보존','질문 속 조건마다 필요한 근거를 남겨요.','여러 질문의 준비물을 하나씩 확인해요.','한 조건의 조각만 남는 일을 줄여요.'),
  entry('limit','앞의 조각만 남기기','상위 N개 제한','순위가 앞인 조각만 남겨요.','추천 목록의 앞부분만 읽어요.','개수가 적으면 빨라지지만 뒤의 정답을 놓칠 수 있어요.'),
  entry('min_score','점수가 낮은 조각 빼기','점수 하한','정한 점수보다 낮은 조각은 빼요.','기준에 못 미친 메모는 치워요.','기준을 높이면 관련 없는 조각과 함께 필요한 근거도 빠질 수 있어요.'),
  entry('index_text','검색에 쓸 글 만들기','색인 텍스트','조각의 제목과 본문 중 검색에 쓸 부분을 정해요.','찾아보기 카드에 적을 내용을 정해요.','같은 원문이어도 검색에 보이는 글이 달라져요.'),
  entry('normalize','질문 공백 정리','정규화','연속 공백과 줄바꿈을 정리해요.','질문을 한 줄로 정돈해요.','표현을 유지하면서 검색 입력을 일정하게 만들어요.'),
  entry('detect_models','질문에서 모델명 찾기','모델명 감지','어떤 제품의 질문인지 찾아요.','책의 제품 이름표를 확인해요.','다른 제품의 근거가 섞이는 일을 줄여요.'),
  entry('regex_replace','질문 표현 바꾸기','정규식 치환','정한 규칙에 맞는 질문 표현을 바꿔요.','물어볼 말의 반복 표현을 고쳐요.','규칙을 잘못 정하면 필요한 말도 바뀔 수 있어요.'),
  entry('summary', '조각 요약하기', '모델 요약', '문서 조각의 핵심 내용을 짧게 정리해요.', '긴 메모에서 중요한 줄만 골라요.', '요약한 글을 검색에 쓰면 찾는 기준이 달라져요.'),
  entry('home', '노선도', '홈', '문서 준비부터 답과 비교까지 가는 길을 보여 줘요.', '실험실의 노선 안내판이에요.', '역을 누르면 그 단계로 바로 갈 수 있어요.'),
  entry('workbench', '단계별로 만들기', '워크벤치', '역 하나씩 설정과 결과를 확인해요.', '직접 운전해 보는 연습 노선이에요.', '기본값으로 끝까지 실행한 뒤 한 가지씩 바꿔 보세요.'),
  entry('data', '데이터 준비', '데이터', '문서를 읽고 조각을 나눠 검색할 준비를 해요.', '질문 노선에 보낼 재료를 준비해요.', '한 번 준비한 결과를 다른 작업에서 다시 쓸 수 있어요.'),
  entry('experiments', '비교 실험', 'A/B 실험', '같은 질문에 설정 한 가지를 바꿔 비교해요.', '두 갈래 노선에서 어느 길이 잘 찾는지 봐요.', '정답 쪽을 찾은 질문 수로 설정을 비교할 수 있어요.'),
  entry('hybrid', '뜻과 단어로 함께 찾기', '하이브리드 검색', '뜻으로 찾기와 단어로 찾기를 함께 써요.', '두 사람이 고른 책을 함께 살펴봐요.', '뜻이 비슷한 글과 정확한 오류 코드를 함께 찾을 수 있어요.'),
  entry('build_index', '검색 색인 만들기', '인덱스 빌드', '문서 조각을 검색할 수 있도록 모아 둬요.', '질문을 받을 책장을 준비해요.', '준비한 문서와 모델로 질문에 맞는 조각을 찾을 수 있어요.'),
  entry('parse', '문서 읽기', '파싱', 'PDF에서 글과 표를 꺼내요.', '책을 펼쳐 필요한 글을 옮겨 적는 단계예요.', '읽는 방법을 바꾸면 표와 문장의 모양이 달라져요.'),
  entry('chunking', '조각 나누기', '청킹', '긴 글을 찾기 좋은 크기로 잘라요.', '책에 작은 메모지를 붙이는 것과 같아요.', '작게 나누면 정확히 찾기 쉽고, 크게 나누면 앞뒤 내용을 함께 볼 수 있어요.'),
  entry('embed', '검색용 변환, 색인', '문서 임베딩, 색인', '조각을 뜻이 비슷하면 가까워지는 숫자로 바꿔 모아 둬요.', '뜻에 따라 책을 꽂는 책장이에요.', '변환 모델을 바꾸면 뜻이 비슷하다고 판단하는 기준과 시간이 달라져요.'),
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
  entry('ndcg5','정답 근거를 앞에 모은 참고 점수','nDCG@5','앞의 다섯 조각에 정답 근거가 모였는지 봐요.','좋은 추천을 먼저 보여 주는 순서표예요.','조각을 나누는 방식의 영향으로 1을 넘을 수도 있어요. 정답 쪽 기준 점수도 함께 봐요.'),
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
const aliases = { pdf:'parse', pdf_parsing:'parse', embedding:'embed', indexes:'embed', vector_indexing:'embed', query_processing:'query', dense_retrieval:'dense', bm25_retrieval:'bm25', rrf_fusion:'fusion', weighted_fusion:'fusion', reranking:'rerank', post:'rerank', context_assembly:'context', prompt_construction:'prompt', llm_generation:'generation', answer:'generation', citation_validation:'validation', online:'question', offline:'index' };
export const glossary = (key) => {const normalized=String(key || '').split('/').at(-1).split(/[:#]/)[0].split('.').at(-1); return GLOSSARY.find(item=>item.key===(aliases[normalized] || normalized));};
export const plain = (key) => glossary(key)?.plain || key;
export const explanation = (key) => { const item = glossary(key); return item ? `${item.term}  ${item.what} ${item.effect}` : ''; };
export const WORKFLOW_KEYS = ['parse','chunking','embed','query','query_embedding','dense','bm25','fusion','rerank','context','prompt','generation','validation'];
export const LINES = { prep: '준비 노선', question: '질문 노선', compare: '비교 노선' };

const ENGLISH_TERMS={parse:'parsing pdf',chunking:'chunking chunk',embed:'embedding document embeddings vector',query_embedding:'query embedding',top_k:'top-k top k top_k',dataset:'evaluation dataset eval',index:'index indexing',trace:'trace tracing',model:'embedding model',cache:'cache caching',preset:'preset',retrieval:'retrieval search',fusion:'fusion rrf',rerank:'rerank reranking',context:'context',prompt:'prompt',generation:'generation llm',validation:'citation validation'};
export const findTerms=query=>GLOSSARY.filter(item=>[item.key,item.plain,item.term,item.what,ENGLISH_TERMS[item.key] || ''].join(' ').toLowerCase().includes(query.trim().toLowerCase()));
