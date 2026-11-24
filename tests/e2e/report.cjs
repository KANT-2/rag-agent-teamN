const fs = require("node:fs");
const path = require("node:path");
const directories = process.argv.slice(2);
if (!directories.length)
  throw new Error("Pass one or more E2E artifact directories");
const read = (dir, name, fallback) => {
  const filename = path.join(dir, name);
  return fs.existsSync(filename)
    ? JSON.parse(fs.readFileSync(filename))
    : fallback;
};
const controls = new Map();
const outcomes = new Map();
const retries = [];
const events = [],
  errors = [],
  unexpected = [];
for (const dir of directories) {
  for (const item of read(dir, "controls.json", [])) {
    const key = item.id + ":" + item.tag;
    const previous = controls.get(key);
    controls.set(key, {
      ...item,
      interacted: item.interacted || previous?.interacted,
      observed: item.observed || previous?.observed,
    });
  }
  for (const result of read(dir, "results.json", [])) {
    const previous = outcomes.get(result.name);
    if (previous?.status === "failed") retries.push({
      name: result.name, previous: previous.status, current: result.status,
      previousDirectory: previous.directory, currentDirectory: path.resolve(dir),
    });
    outcomes.set(result.name, { ...result, directory: path.resolve(dir) });
  }
  events.push(...read(dir, "events.json", []));
  errors.push(...read(dir, "browser-errors.json", { errors: [] }).errors);
  unexpected.push(...read(dir, "unexpected-responses.json", []));
}
const results = [...outcomes.values()];
const inventory = read(directories.at(-1), "inventory.json", []);
if (!inventory.length) throw new Error("The latest E2E inventory is required");
const currentSites = new Map(inventory.map((item) => [item.id + ":" + item.tag, item.code]));
const excluded = {
  "frontend/components/ui.jsx:160":
    "Button 공통 래퍼. 호출 위치의 식별자가 DOM에 전달되므로 각 호출 위치에서 집계.",
  "frontend/components/pipeline/PipelineEditor.jsx:240":
    "현재 화면에서 retrieval 편집기를 여는 호출 경로가 없음.",
  "frontend/components/pipeline/PipelineEditor.jsx:263":
    "현재 화면에서 retrieval 편집기를 여는 호출 경로가 없음.",
};
const buttons = [...controls.values()].filter((i) =>
  ["button", "Button"].includes(i.tag) && currentSites.get(i.id + ":" + i.tag) === i.code,
);
const targets = buttons.filter((i) => !excluded[i.id]);
const tested = targets.filter((i) => i.interacted);
const missing = targets.filter((i) => !i.interacted);
const cell = (text) =>
  String(text).replaceAll("|", "\\|").replaceAll("\n", " ");
let markdown = "# 전체 E2E 검사 결과\n\n";
markdown += `- 시나리오: ${results.filter((r) => r.status === "passed").length} 통과 / ${results.filter((r) => r.status === "failed").length} 실패\n`;
markdown += `- 브라우저 실행 오류: ${errors.length}건, 예상하지 않은 HTTP 오류: ${unexpected.length}건\n`;
markdown += `- 현재 화면의 명시적 버튼 구현 위치: ${tested.length}/${targets.length} 클릭 확인\n`;
markdown += `- 공통 래퍼·현재 호출 경로 없는 코드: ${buttons.length - targets.length}개 별도 분류\n`;
markdown += `- 실제 SQLite·PDF·API·워커 사용. 외부 OpenAI HTTP 응답과 공식 문서 식별 정보는 합성 fixture 사용.\n`;
markdown += `- 실제 Google OAuth 왕복, 외부 MCP 클라이언트, Portal 제출, 운영 Docker/Qdrant 연결은 이 로컬 검사에 포함되지 않음.\n\n`;
markdown += "## 시나리오\n\n| 결과 | 검사 | 시간 |\n|---|---|---|\n";
for (const r of results)
  markdown += `| ${r.status === "passed" ? "통과" : "실패"} | ${cell(r.name)} | ${(r.ms / 1000).toFixed(2)}초 |\n`;
if (retries.length) {
  markdown += "\n## 재검사 이력\n\n같은 시나리오는 입력한 디렉터리 순서의 마지막 실행 결과로 집계합니다. 이전 실패 기록은 원래 디렉터리에 보존합니다.\n\n";
  for (const retry of retries)
    markdown += `- ${cell(retry.name)}: ${retry.previous} → ${retry.current}. 이전 기록: ${retry.previousDirectory}, 재검사: ${retry.currentDirectory}\n`;
}
markdown +=
  "\n## 버튼별 확인\n\n같은 구현에서 생성되는 반복 행은 구현 위치 하나로 집계합니다. 링크·SVG 버튼·입력·설정 선택은 events.json과 controls.json에 별도로 기록합니다.\n\n";
markdown += "| 소스 위치 | 결과 | 실제 클릭한 이름 |\n|---|---|---|\n";
for (const i of buttons.sort((a, b) => a.id.localeCompare(b.id))) {
  const labels = [
    ...new Set(
      events
        .filter((e) => e.type === "click" && e.source === i.id)
        .map((e) => e.label),
    ),
  ].filter(Boolean);
  markdown += `| ${i.id} | ${excluded[i.id] ? cell(excluded[i.id]) : i.interacted ? "클릭 확인" : "미검사"} | ${cell(labels.slice(0, 8).join(", "))} |\n`;
}
if (missing.length)
  markdown +=
    "\n미검사 버튼이 남아 있으므로 전체 버튼 통과로 판정하지 않습니다.\n";
const output = path.resolve(directories[0]);
fs.writeFileSync(path.join(output, "report.md"), markdown);
fs.writeFileSync(
  path.join(output, "summary.json"),
  JSON.stringify(
    {
      scenarios: results.length,
      passed: results.filter((r) => r.status === "passed").length,
      failed: results.filter((r) => r.status === "failed").length,
      browserErrors: errors.length,
      unexpectedResponses: unexpected.length,
      buttonSites: targets.length,
      clickedButtonSites: tested.length,
      missingButtonSites: missing.map((i) => i.id),
      excluded,
      retries,
      directories: directories.map((d) => path.resolve(d)),
    },
    null,
    2,
  ),
);
console.log(
  `Report: ${output}/report.md; buttons ${tested.length}/${targets.length}`,
);
