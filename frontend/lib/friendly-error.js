export function friendlyError(error) {
  const text = error?.message || String(error || '');
  if (/401|403|api.?key|API 키|인증|권한|credential/i.test(text)) return { reason:'모델을 사용할 키나 권한을 확인해야 해요.', action:'설정에서 키 확인하기', view:'settings' };
  if (error?.status===429 || /429|rate.?limit|quota|(?:모델|API).{0,12}(?:사용량|요청 한도)/i.test(text)) return { reason:'모델 사용량이 몰렸거나 사용 한도에 닿았어요. 잠시 뒤 다시 실행해 보세요.', action:'모델 설정 확인하기', view:'settings' };
  if (/index|색인|임베딩|embed/i.test(text)) return { reason:'찾아볼 문서 조각이 준비되지 않았거나 변환 설정이 맞지 않아요.', action:'검색용 변환, 색인 준비하기', view:'embedding' };
  if (/pdf|file.*not|파일|문서/i.test(text)) return { reason:'원본 문서를 읽지 못했어요. 문서와 읽기 설정을 확인해 주세요.', action:'문서 읽기 확인하기', view:'pdf' };
  if (/timeout|timed.?out|시간.?초과|연결|network|fetch/i.test(text)) return { reason:'응답을 기다리다 연결이 멈췄어요. 잠시 뒤 다시 실행해 보세요.', action:'단계별 작업에서 다시 실행하기', view:'rag-work' };
  return { reason:'이 단계를 끝내지 못했어요. 입력과 앞 단계 결과를 확인한 뒤 다시 실행해 보세요.', action:'단계별 작업 확인하기', view:'rag-work' };
}
