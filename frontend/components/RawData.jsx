import { CopyText } from "./CopyText.jsx";
import { displayIdentity } from "../lib/format.js";

/** 서버가 준 원본 JSON 은 복사 버튼으로만 둔다. 계정 이메일은 닉네임으로 바꿔 보인다. */
export function RawData({ data, summary = "원본 데이터" }) {
  return <CopyText text={() => JSON.stringify(data, displayIdentity, 2)} label={`${summary} 복사`} />;
}
