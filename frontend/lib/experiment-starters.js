export const STARTERS = {
 chunks: { label:'조각 크기 400자와 900자', stage:'chunking', a:'builtin:chunk400', b:'builtin:chunk900', effect:'작게 나누면 정확히 찾기 쉽고, 크게 나누면 앞뒤 내용을 함께 봐요.' },
 search: { label:'뜻으로만 찾기와 단어도 함께 찾기', stage:'retrieval', a:'builtin:dense', b:'builtin:hybrid', effect:'단어도 함께 쓰면 모델명과 오류 코드를 찾는 데 도움이 돼요.' },
};
export const BUILTIN_CHOICES = {
 chunking: [ { value:'builtin:chunk400', name:'조각 400자', body:'builtin:chunk400' }, { value:'builtin:chunk900', name:'조각 900자', body:'builtin:chunk900' } ],
 retrieval: [ { value:'builtin:dense', name:'뜻으로만 찾기', body:'builtin:dense' }, { value:'builtin:hybrid', name:'단어도 함께 찾기', body:'builtin:hybrid' } ],
};
