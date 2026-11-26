/* Read-only browser verification against a rehearsed migration DB. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");
const { verifyGraph } = require("./trace-geometry.cjs");
const { expect } = require("playwright/test");

(async () => {
  const output = process.env.E2E_DIR;
  assert.ok(output && process.env.E2E_URL);
  const browser = await chromium.launch({
    executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  const page = await browser.newPage({ baseURL: process.env.E2E_URL, viewport: { width: 1440, height: 1000 } });
  const errors = [];
  const unexpected = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("response", (response) => {
    if (response.url().includes("/api/") && response.status() >= 400) unexpected.push({ url: response.url(), status: response.status() });
  });
  let verified = 0;
  try {
    const response = await page.request.get("/api/runs?limit=500");
    assert.equal(response.status(), 200);
    const runs = await response.json();
    assert.equal(runs.length, 31);
    await page.goto("/traces");
    const traces = (await (await page.request.get('/api/learning/trace-list?category=questions&limit=100')).json()).records;
    await expect(page.locator('.file-list[aria-label="실행 기록 목록"] > li')).toHaveCount(traces.length);
    await expect(page.locator('#trace-source')).toHaveValue('all');
    for (const trace of traces.filter(trace => !runs.some(run => run.trace_id === trace.trace_id))) {
      await page.goto(`/traces?trace=${trace.trace_id}`);
      await expect(page.locator('.trace-route')).toBeVisible();
      await verifyGraph(page);
    }
    for (const run of runs) {
      await page.locator('.file-list[aria-label="실행 기록 목록"] button').filter({ hasText: run.question }).click();
      await expect(page).toHaveURL(new RegExp(`/traces\\?trace=${run.trace_id}$`));
      await expect(page.locator(".trace-question")).toContainText(run.question);
      await expect(page.locator(".trace-route")).toBeVisible();
      await verifyGraph(page);
      const stages = await (await page.request.get(`/api/traces/${run.trace_id}`)).json();
      const generation = stages.findIndex((stage) => stage.stage_name === "llm_generation");
      assert.ok(generation >= 0);
      await expect(page.locator(".wf-row")).toHaveCount(stages.length);
      await page.locator("summary").filter({hasText:"시간 자세히"}).click();
      await page.locator(".wf-row").nth(generation).click();
      const detail = await (await page.request.get(`/api/runs/${run.run_id}`)).json();
      await page.locator(".trace-stage-extra > summary").click();
      await expect(page.locator("#stage-view .answer-box")).toContainText(detail.result.generation.answer.trim().slice(0, 40));
      verified += 1;
    }
    await page.goto('/traces?trace=tr_20261123093907_74b8b6a9');
    await expect(page.locator('.file-list[aria-label="실행 기록 목록"] button[aria-current="true"]')).toContainText('대기 모드 소비 전력');
    await verifyGraph(page);
    await expect(page.locator('.edge[data-from="query_processing"][data-to="dense_retrieval"]')).toHaveCount(0);
    await page.getByRole('region', {name:'파이프라인 흐름', exact:true}).screenshot({path:path.join(output, 'graph-desktop.png')});
    await page.setViewportSize({ width: 390, height: 844 });
    await verifyGraph(page);
    await page.getByRole('region', {name:'파이프라인 흐름', exact:true}).screenshot({path:path.join(output, 'graph-mobile.png')});
    await page.screenshot({ path: path.join(output, "trace-mobile.png"), fullPage: true });
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.screenshot({ path: path.join(output, "migrated-requests.png"), fullPage: true });
    await page.goto("/rag-work");
    await expect(page.locator("#work-list")).toContainText("아직 시작한 작업이 없어요.");
    assert.deepEqual(await (await page.request.get("/api/rag-work")).json(), []);
    assert.deepEqual(await (await page.request.get("/api/experiments")).json(), []);
    assert.deepEqual(errors, []);
    assert.deepEqual(unexpected, []);
    fs.writeFileSync(path.join(output, "migration-browser.json"), JSON.stringify({ status: "passed", requests: verified, errors, unexpected }, null, 2));
    console.log(JSON.stringify({ status: "passed", requests: verified }));
  } catch (error) {
    await page.screenshot({ path: path.join(output, "migration-browser-failed.png"), fullPage: true });
    throw error;
  } finally {
    await browser.close();
  }
})().catch((error) => { console.error(error); process.exitCode = 1; });
