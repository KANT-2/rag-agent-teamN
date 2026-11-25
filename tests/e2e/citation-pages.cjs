/* Focused real-browser regression for source-page UI. All HTTP is fixture-local; no DB/provider. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { build } = require("esbuild");
const { chromium, expect } = require("playwright/test");

const root = path.resolve(__dirname, "../..");
const output = path.resolve(process.env.E2E_OUTPUT || path.join(root, ".uitest", `citation-pages-${Date.now()}`));
const cases = [], errors = [], unexpected = [];
const chunk = { chunk_id: "merged", source_file: "merged.pdf", pdf_page: 1, pdf_pages: [1, 2],
  printed_pages: ["i", "ii"], text: "First page introduction. Second page contains the cited fact.",
  level: "chunk", section_title: "Cross-page passage", section_path: ["Cross-page passage"],
  char_start: 0, char_end: 70, token_count: 20, applicable_models: [] };
const source = `
import React from "react";
import { createRoot } from "react-dom/client";
import { WorkResultPanel } from "./frontend/screens/workbench/WorkResults.jsx";
import { StageDetail } from "./frontend/screens/traces/StageDetail.jsx";
import { PreviewProvider, HitList, PdfSourceLinks, VectorLink, ArtifactLink } from "./frontend/components/previews.jsx";
const chunk = ${JSON.stringify(chunk)};
const exact = {...chunk, label: "C1", pdf_page: 2, printed_page: "ii", exists_in_context: true, page_matches: true};
const ambiguous = {...chunk, label: "C1", pdf_page: null, exists_in_context: true, page_matches: null,
  notes: ["The cited passage spans multiple source pages."]};
const root = createRoot(document.getElementById("root"));
const image = page => "data:image/svg+xml," + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="320" height="220"><text x="30" y="60">Page ' + page + '</text></svg>');
let sequence = 0;
window.show = kind => {
  const row = kind.includes("exact") ? exact : ambiguous;
  let component;
  if (kind.startsWith("work")) component = <WorkResultPanel stage="validation" offset={0}
    result={{config: {steps: [{op: "citations", params: {}}]}, summary: {status: row.pdf_page ? "valid" : "ambiguous_page"}, rows: [row]}}
    source={{filename: "merged.pdf", image, goTo: () => {}}} />;
  else if (kind.startsWith("trace")) component = <StageDetail stages={[]} heading={null}
    stage={{stage_name: "citation_validation", status: "ok", duration_ms: 1, config_snapshot: {},
      input_reference: {inline: {answer: "A sourced fact [C1]."}},
      output_reference: {inline: {status: row.pdf_page ? "valid" : "ambiguous_page", citations: [row]}}}} />;
  else if (kind === "retrieval") component = <HitList hits={[{...chunk, rank: 1, score: 0.9, retrieval_method: "dense"}]} />;
  else if (kind === "noncontiguous") component = <PdfSourceLinks source={{...ambiguous, pdf_pages: [1, 3], printed_pages: ["i", "iii"]}} citation />;
  else if (kind === "vector") component = <VectorLink indexVersion="idx_fixture" row={0} />;
  else if (kind === "artifact") component = <ArtifactLink path="fixture/chunk.json" label="청크 산출물" />;
  root.render(<PreviewProvider key={++sequence}>{component}</PreviewProvider>);
};
window.show("work-exact");
`;

(async () => {
  fs.mkdirSync(output, { recursive: true });
  const bundle = await build({ stdin: { contents: source, resolveDir: root, loader: "jsx" },
    bundle: true, write: false, platform: "browser", jsx: "automatic", format: "iife" });
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined });
  const page = await browser.newPage();
  page.on("pageerror", error => errors.push(String(error)));
  await page.route("**/*", async route => {
    const url = new URL(route.request().url());
    if (url.pathname === "/") return route.fulfill({ contentType: "text/html", body: '<!doctype html><html lang="ko"><meta charset="utf-8"><div id="root"></div></html>' });
    if (url.pathname === "/api/operators") return route.fulfill({ json: { operators: [], slots: [] } });
    if (url.pathname === "/api/indexes/idx_fixture/vectors/0") return route.fulfill({ json: {
      vector_row: 0, dim: 2, norm: 1, chunk, embed: { provider: "fixture", model: "fixture" }, search_text: chunk.text } });
    if (url.pathname === "/api/artifacts/item") return route.fulfill({ json: { rows: 1,
      data: url.searchParams.get("path").endsWith(".npy") ? [1, 0] : chunk } });
    if (/^\/api\/documents\/merged.pdf\/pages\/2$/.test(url.pathname)) return route.fulfill({ json: {
      page: { printed_page: "ii", text: "Second page contains the cited fact." } } });
    if (/^\/api\/documents\/merged.pdf\/pages\/2\/image$/.test(url.pathname)) return route.fulfill({
      contentType: "image/svg+xml", body: '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"><text x="5" y="50">Page 2</text></svg>' });
    unexpected.push(url.pathname);
    return route.fulfill({ status: 404, json: { detail: "Unexpected fixture request" } });
  });
  const links = scope => scope.locator('a[href*="/pdf?"]');
  const pages = async scope => (await links(scope).evaluateAll(nodes => nodes.map(node => new URL(node.href).searchParams.get("page")))).map(Number);
  const run = async (name, fn) => {
    const started = Date.now();
    await fn();
    cases.push({ name, passed: true, milliseconds: Date.now() - started });
    console.log(`PASS ${name}`);
  };
  try {
    await page.goto("http://citation-ui.test/");
    await page.addScriptTag({ content: bundle.outputFiles[0].text });
    await run("resolved citation overrides broad context in card and original image", async () => {
      await expect(page.locator(".work-row")).toBeVisible();
      assert.deepEqual(await pages(page.locator(".work-row")), [2]);
      await expect(page.locator(".work-evidence-source img")).toHaveAttribute("alt", "원본 PDF 2쪽");
      await expect(page.locator("select option")).toHaveCount(1);
      await expect(page.locator("select option")).toContainText("PDF 2쪽");
      await expect(page.locator(".work-row")).toContainText("인쇄 ii쪽");
      await page.locator(".work-row").getByRole("link", { name: "PDF 2쪽 보기", exact: true }).click();
      await expect(page.getByRole("dialog", { name: "PDF 2쪽", exact: true })).toBeVisible();
      await expect(page.getByRole("dialog").locator("pre")).toContainText("Second page contains the cited fact.");
      await page.getByRole("button", { name: "닫기", exact: true }).click();
    });
    await run("ambiguous citation exposes full range and lets reviewer select second page", async () => {
      await page.evaluate(() => window.show("work-ambiguous"));
      await expect(page.locator(".work-row")).toContainText("PDF 1–2쪽 · 인용 쪽 미확정");
      assert.deepEqual(await pages(page.locator(".work-row")), [1, 2]);
      await expect(page.locator(".work-row")).toContainText("인쇄 i, ii쪽");
      await expect(page.locator("select option")).toHaveCount(2);
      await page.locator("select").selectOption("1");
      await expect(page.locator(".work-evidence-source img")).toHaveAttribute("alt", "원본 PDF 2쪽");
      await expect(page.locator("article")).not.toContainText("인용 정상");
    });
    await run("retrieval representative page never hides the complete chunk range", async () => {
      await page.evaluate(() => window.show("retrieval"));
      await expect(page.locator(".row-meta")).toContainText("PDF 1–2쪽");
      assert.deepEqual(await pages(page.locator("#root")), [1, 2]);
      await expect(page.locator("#root")).not.toContainText("인용 쪽 미확정");
    });
    await run("trace validation preserves unresolved range and resolved second-page link", async () => {
      await page.evaluate(() => window.show("trace-ambiguous"));
      await page.locator(".trace-stage-extra:not([open]) > summary").click();
      await expect(page.locator("#stage-view")).toContainText("PDF 1–2쪽 · 인용 쪽 미확정");
      assert.deepEqual(await pages(page.locator("#stage-view")), [1, 2]);
      await page.evaluate(() => window.show("trace-exact"));
      await page.locator(".trace-stage-extra:not([open]) > summary").click();
      await expect(page.locator("#stage-view")).toContainText("인용 정상");
      assert.deepEqual(await pages(page.locator("#stage-view")), [2]);
    });
    await run("nonconsecutive source pages do not imply an absent middle page", async () => {
      await page.evaluate(() => window.show("noncontiguous"));
      await expect(page.locator("#root")).toContainText("PDF 1, 3쪽 · 인용 쪽 미확정");
      assert.deepEqual(await pages(page.locator("#root")), [1, 3]);
    });
    await run("vector and artifact previews retain navigation to both source pages", async () => {
      await page.evaluate(() => window.show("vector"));
      await page.getByRole("link", { name: "벡터 0행 보기", exact: true }).click();
      const vector = page.getByRole("dialog", { name: "벡터 0행", exact: true });
      await expect(vector).toContainText("PDF 1–2쪽");
      assert.deepEqual(await pages(vector), [1, 2]);
      await page.getByRole("button", { name: "닫기", exact: true }).click();
      await page.evaluate(() => window.show("artifact"));
      await page.getByRole("link", { name: "청크 산출물", exact: true }).click();
      const artifact = page.getByRole("dialog", { name: "chunk.json", exact: true });
      await expect(artifact).toContainText("PDF 1–2쪽");
      assert.deepEqual(await pages(artifact), [1, 2]);
    });
    assert.deepEqual(errors, []);
    assert.deepEqual(unexpected, []);
    console.log(`${cases.length} citation-page UI scenarios passed`);
  } catch (error) {
    try {
      await page.screenshot({ path: path.join(output, "failure.png"), fullPage: true });
      fs.writeFileSync(path.join(output, "failure.html"), await page.content());
    } catch { /* Preserve the original assertion or browser-launch failure. */ }
    throw error;
  } finally {
    fs.writeFileSync(path.join(output, "report.json"), JSON.stringify({ cases, errors, unexpected }, null, 2));
    console.log(`Report: ${path.join(output, "report.json")}`);
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
