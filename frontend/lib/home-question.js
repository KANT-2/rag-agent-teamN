import { api } from "./api.js";
import { useAction } from "./hooks.js";

/** 기존 작업 API와 공통 실행 상태 훅을 홈에서도 쓴다. */
export function useHomeQuestion(onArrived) {
  return useAction(async (question, indexVersion) => {
    const result = await api("/rag-work", { method: "POST", sendKey: true,
      body: { question, index_version: indexVersion } });
    onArrived(result);
    if (result.error) throw new Error(result.error);
    return result;
  });
}
