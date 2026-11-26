import { glossary } from "./glossary.js";
export const STARTERS = {
 chunks: { label:'조각 크기 400자와 900자', stage:'chunking', a:'builtin:chunk400', b:'builtin:chunk900', effect:glossary('chunking').effect },
 search: { label:'뜻으로만 찾기와 단어도 함께 찾기', stage:'retrieval', a:'builtin:dense', b:'builtin:hybrid', effect:glossary('bm25').effect },
};
export const BUILTIN_CHOICES = {
 chunking: [ { value:'builtin:chunk400', name:'조각 400자', body:'builtin:chunk400' }, { value:'builtin:chunk900', name:'조각 900자', body:'builtin:chunk900' } ],
 retrieval: [ { value:'builtin:dense', name:'뜻으로만 찾기', body:'builtin:dense' }, { value:'builtin:hybrid', name:'단어도 함께 찾기', body:'builtin:hybrid' } ],
};
