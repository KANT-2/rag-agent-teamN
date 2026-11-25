import { glossary } from "./glossary.js";
/** 기술 옵션을 보여 주는 모든 공통 폼에서 쓰는 짧은 안내예요. */
export const OPTION_COPY = {
 top_k: [glossary('top_k').plain, glossary('top_k').effect],
 size: ['조각 하나의 크기', '작으면 좁고 정확하게, 크면 앞뒤 내용을 함께 찾아요.'],
 overlap: ['앞 조각과 겹칠 길이', '경계에서 문장이 끊기는 걸 줄여요.'],
 exact: ['모든 조각을 빠짐없이 비교하기', '더 꼼꼼히 찾지만 오래 걸려요.'],
 weights: ['검색 방법별 믿을 정도', '값이 클수록 그 방법의 결과를 더 믿어요.'],
 weight: ['이 검색 방법을 믿을 정도', '값이 클수록 이 방법의 결과를 더 믿어요.'],
 dense_weight: ['뜻으로 찾기를 믿을 정도', '값이 클수록 뜻이 비슷한 결과를 더 앞에 둬요.'],
 bm25_weight: ['단어로 찾기를 믿을 정도', '값이 클수록 같은 단어가 있는 결과를 더 앞에 둬요.'],
 k: ['순위 차이를 완만하게 하는 값', '크면 앞 순위와 뒤 순위의 차이가 줄어요.'],
 max_tokens: ['근거를 담을 최대 길이', '길면 더 많은 근거를 읽지만 느려져요.'],
 max_output_tokens: ['답을 쓸 최대 길이', '너무 작으면 답이 중간에 끊길 수 있어요.'],
 temperature: ['답 표현의 자유로움', '작으면 같은 질문에 비슷한 표현으로 답해요.'],
 model: ['사용할 모델', '모델에 따라 속도와 품질, 비용이 달라져요.'],
};
export const BASIC_OPTIONS = new Set(['size','overlap','top_k','model','version']);
