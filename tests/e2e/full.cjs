/* Every scenario uses the real browser, API, ORM and worker; only external HTTP is doubled. */
const assert = require("node:assert/strict");
const { guardResponseWaits } = require("./response-waits.cjs");
const { openVersionDetails } = require("./review-helpers.cjs");
const { reviewScenarios } = require("./review-fixes.cjs");
const fs = require("node:fs");
const path = require("node:path");
const { spawn } = require("node:child_process");
const { chromium } = require("playwright");
const { verifyGraph } = require("./trace-geometry.cjs");
const { learningScenarios } = require("./learning.cjs");
const { beginnerScenarios } = require("./beginner-lab.cjs");
const { uxRound2Scenarios } = require("./ux-round2.cjs");
const { uxRound3Scenarios } = require("./ux-round3.cjs");
const { yLabScenarios } = require("./y-lab.cjs");
const { zScenarios } = require('./z-round.cjs');
const { workExperimentScenarios } = require('./work-experiments.cjs');
async function openSourcePicker(root) {
  for(const toggle of await root.locator('.version-picker-selection > button').all()) {
    if(await toggle.isVisible() && await toggle.getAttribute('aria-expanded')==='false') await toggle.click();
  }
}
const { uxScenarios } = require("./ux-round.cjs");
const { jobsScenarios } = require("./jobs.cjs");
const { homeScenarios } = require("./home-transit.cjs");
const { formScenarios } = require("./form-geometry.cjs");
const { assertExperimentFits, clickReachable } = require("./experiment-geometry.cjs");
const { expect } = require("playwright/test");
const out = process.env.E2E_DIR;
const baseURL = process.env.E2E_URL;
const config = JSON.parse(fs.readFileSync(path.join(out, "config.json")));
const results = [],
  events = [],
  seen = new Map(),
  errors = [],
  responses = [];
let currentScenario = "";
let page,
  browser,
  context,
  worker,
  workId,
  comparisonId,
  pdfVersion,
  chunkVersion,
  embedVersion,
  searchVersion,
  experimentId;
const statePath = path.join(out, "state.json");
if (fs.existsSync(statePath))
  ({
    workId,
    comparisonId,
    pdfVersion,
    chunkVersion,
    embedVersion,
    searchVersion,
    experimentId,
  } = JSON.parse(fs.readFileSync(statePath)));
const json = async (r) => {
  assert.ok(r.ok(), `${r.status()}: ${await r.text()}`);
  return r.json();
};
const api = async (method, route, data) =>
  json(
    await page.request[method]("/api" + route, {
      data,
      headers: { Origin: baseURL },
    }),
  );
const go = async (route) => {
  const target = new URL(route === "home" ? "/" : "/" + route, baseURL);
  if (!page.url().startsWith(baseURL + "/")) await page.goto(target.href);
  else
    await page.evaluate((href) => {
      const link = document.createElement("a");
      link.href = href;
      document.body.append(link);
      link.click();
      link.remove();
    }, target.href);
  await page.waitForURL(target.href);
  await page.evaluate(
    () =>
      new Promise((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(resolve)),
      ),
  );
  await page.locator("#main-content").waitFor();
};
const button = (name, root = page) =>
  root.getByRole("button", { name, exact: true });
const dialog = (name) => page.getByRole("dialog", { name, exact: true });
const click = async (name, root = page) => {
  await button(name,root).click();
};
const poll = async (read, done, timeout = 60000) => {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    const result = await read();
    if (result?.status === "failed")
      throw new Error(result.error || JSON.stringify(result));
    if (done(result)) return result;
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error("Polling timed out");
};
const step = async (name, run) => {
  if (
    process.argv.includes("--only") &&
    !name.includes(process.argv[process.argv.indexOf("--only") + 1])
  )
    return;
  const started = Date.now();
  currentScenario = name;
  try {
    await run();
    results.push({ name, status: "passed", ms: Date.now() - started });
    console.log("PASS " + name);
  } catch (error) {
    results.push({
      name,
      status: "failed",
      error: error.stack,
      ms: Date.now() - started,
    });
    console.error("FAIL " + name + ": " + error.message);
    await page
      .screenshot({
        path: path.join(out, `failure-${results.length}.png`),
        fullPage: true,
      })
      .catch(() => {});
    fs.writeFileSync(
      path.join(out, `failure-${results.length}.html`),
      await page.content(),
    );
    // Keep testing independent features after a failed scenario.
    for (let i = 0; i < 3; i++) {
      const opened = page.locator("dialog[open]").last();
      if (!(await opened.count())) break;
      await opened
        .getByRole("button", { name: "닫기", exact: true })
        .click({ timeout: 1000 })
        .catch(() => page.keyboard.press("Escape"));
    }
  }
  fs.writeFileSync(
    path.join(out, "results.json"),
    JSON.stringify(results, null, 2),
  );
  fs.writeFileSync(
    statePath,
    JSON.stringify({
      workId,
      comparisonId,
      pdfVersion,
      chunkVersion,
      embedVersion,
      searchVersion,
      experimentId,
    }),
  );
};
async function expandAdvanced(root = page) {
  // 접힌 영역은 없고, 요약 줄의 '바꾸기' 버튼만 연다. 열면 선택자에서 빠지므로 매번 첫 번째를 다시 찾는다.
  const toggles=root.locator('button.reveal-toggle[aria-expanded="false"]');
  while(await toggles.count()) await toggles.first().click();
}
async function saveSetting(name, root = page, label = "설정 저장하기") {
  await click(label, root);
  await page.locator("#stage-save-name").fill(name);
  await page.locator("#stage-save-submit").click();
  await expect(page.locator("#stage-save-panel")).toHaveCount(0);
}
async function runStage(stage) {
  await go(`rag-work?work=${workId}&stage=${stage}`);
  await expect(page.locator("#work-run")).toBeEnabled();
  if (stage === "generation")
    await page.locator('textarea[name="question"]').fill("용지 걸림 해결 방법");
  if (stage === "chunking") {
    await expandAdvanced(page.locator("#work-editor"));
    await page
      .locator("#work-editor")
      .getByRole("spinbutton", { name: /^앞 조각과 겹칠 길이/ })
      .fill("5");
    await page
      .locator("#work-editor")
      .getByRole("spinbutton", { name: /^조각 하나의 크기/ })
      .fill("45");
  }
  await page.locator("#work-run").click();
  const confirm = dialog("단계 다시 실행");
  if (await confirm.isVisible().catch(() => false))
    await click("다시 실행", confirm);
  await poll(
    () => api("get", "/rag-work/" + workId),
    (w) => w.job?.status === "done" && w.completed.includes(stage),
  );
  await expect(page.locator("#work-job-message")).toContainText("실행 완료");
}
async function startData(stage, submitName, root) {
  const target =
    stage === "search"
      ? "/api/data/versions/search/jobs"
      : "/api/data/versions/" + stage;
  const response = page.waitForResponse(
    (r) =>
      new URL(r.url()).pathname === target && r.request().method() === "POST",
  );
  const submit = root.locator('.modal-foot button[type="submit"]');
  await expect(submit, submitName).toBeEnabled();
  await submit.click();
  const job = await json(await response);
  return poll(
    () => api("get", "/data/versions/jobs/" + job.job_id),
    (j) => j.status === "done",
  );
}
async function dataRecord(stage, id) {
  const list = await api(
    "get",
    "/data/versions/" + stage + "?status=done&limit=100",
  );
  return id
    ? list.records.find((r) => r.record_id === id)
    : list.records.find(
        (r) => r.kind === (stage === "search" ? "preview" : "version"),
      );
}
async function catalogFilters(view) {
  await go(view);
  const root=page.locator('#view-'+view), search=root.getByRole('searchbox',{name:'버전 검색',exact:true});
  await search.fill('no-such-e2e-version');
  await expect(root.locator('.version-card')).toHaveCount(0);
  await search.fill('');
  await root.getByRole('group',{name:'상태',exact:true}).getByRole('button',{name:'완료',exact:true}).click();
  await expect(root.locator('.version-card').first()).toBeVisible();
  const extra=root.locator('.version-catalog-filters .catalog-extra-filters');
  for(const label of ['오늘','최근 7일','모든 날짜']) await extra.getByRole('group',{name:'만든 날짜'}).getByRole('button',{name:label,exact:true}).click();
  for(const select of await extra.locator('select').all()) {
    const opts=await select.locator('option').evaluateAll(nodes=>nodes.map(n=>n.value));
    if(opts.length>1){await select.selectOption(opts[1]);await select.selectOption('');}
  }
  await root.getByRole('group',{name:'상태',exact:true}).getByRole('button',{name:'전체',exact:true}).click();
}

(async () => {
  browser = await chromium.launch({
    executablePath:
      process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined,
  });
  context = await browser.newContext({
    baseURL,
    permissions: ["clipboard-read", "clipboard-write"],
    viewport: { width: 1440, height: 1000 },
  });
  await context.exposeBinding("e2eEvent", (_source, event) =>
    events.push(event),
  );
  await context.exposeBinding("e2eSeen", (_source, nodes) =>
    nodes.forEach((n) => seen.set(n.source + "|" + n.label, n)),
  );
  await context.addInitScript(() => {
    localStorage.setItem("rag-tour-done", "1");
    for (const type of ["click", "change"])
      document.addEventListener(
        type,
        (event) => {
          const el = event.target.closest("[data-e2e-source]");
          if (el)
            window.e2eEvent({
              type,
              source: el.dataset.e2eSource,
              label:
                el.getAttribute("aria-label") ||
                el.innerText?.slice(0, 100) ||
                el.name ||
                el.id,
              url: location.pathname + location.search,
              disabled: el.disabled || false,
            });
        },
        true,
      );
    setInterval(
      () =>
        window.e2eSeen(
          [...document.querySelectorAll("[data-e2e-source]")]
            .filter((el) => el.getClientRects().length)
            .map((el) => ({
              source: el.dataset.e2eSource,
              tag: el.tagName.toLowerCase(),
              label:
                el.getAttribute("aria-label") ||
                el.innerText?.slice(0, 100) ||
                el.name ||
                el.id,
              disabled: Boolean(el.disabled),
              url: location.pathname + location.search,
            })),
        ),
      400,
    );
  });
  if (process.env.UI_FORM_BASELINE_ASSETS) {
    for (const name of ["styles.css", "react-app.js"])
      await context.route(`**/assets/${name}`, (route) => route.fulfill({ path: path.join(process.env.UI_FORM_BASELINE_ASSETS, name) }));
  }
  page = await context.newPage();
  guardResponseWaits(page);
  page.setDefaultTimeout(10000);
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (msg) => {
    if (
      msg.type() === "error" &&
      !msg.text().startsWith("Failed to load resource")
    )
      errors.push(msg.text());
  });
  page.on("response", (res) => {
    if (res.status() >= 400)
      responses.push({
        path: new URL(res.url()).pathname,
        status: res.status(),
        scenario: currentScenario,
      });
  });
  page.on("dialog", (d) => d.accept());
  try {
    if (process.env.E2E_GOOGLE === "1") {
      await page.goto("/test-only/login/alice@example.test");
      await googleScenarios();
      await page.goto("/test-only/login/alice@example.test");
      await reviewScenarios({step,page,go,api,poll});
      return;
    }
    await step(
      "navigation: all 12 screens, top menu links and empty states",
      async () => {
        await go("home");
        for (const view of [
          "rag-work",
          "traces",
          "jobs",
          "experiments",
          "submission",
          "pdf",
          "chunking",
          "embedding",
          "retrieval",
          "artifacts",
          "settings",
          "home",
        ]) {
          if (view === "artifacts") await go(view);
          else {
            const menu=['chunking','embedding','retrieval'].includes(view) ? '#main-content > div:not([hidden]) .data-nav' : '.top-bar';
            await page.locator(`${menu} a[href="${view === "home" ? "/" : `/${view}`}"]`).first().click();
          }
          await expect(page.locator("h1:visible")).toHaveCount(1);
          await expect(page).toHaveURL(baseURL + (view === "home" ? "/" : `/${view}`));
        }
        await page.keyboard.press("Tab");
        await page.screenshot({
          path: path.join(out, "desktop-home.png"),
          fullPage: true,
        });
      },
    );
    await step(
      "routing: clean URLs, direct loads, reload, history and draft state",
      async () => {
        const probe = await context.newPage();
        try {
          await probe.goto("/settings");
          await expect(probe.locator("#openai-key")).toBeVisible();
          await probe.locator("#openai-key").fill("sk-e2e-unsaved-route-draft");
          await probe.evaluate(() => { window.e2eRouteMarker = "same-document"; });
          await probe.getByRole("link", {name:/Brother RAG Lab/}).click();
          await expect(probe).toHaveURL(baseURL + "/");
          assert.equal(await probe.evaluate(() => window.e2eRouteMarker), "same-document");
          await probe.goBack();
          await expect(probe).toHaveURL(baseURL + "/settings");
          await expect(probe.locator("#openai-key")).toHaveValue("sk-e2e-unsaved-route-draft");
          await probe.goForward();
          await expect(probe).toHaveURL(baseURL + "/");
          await probe.evaluate(() => {
            const link = document.createElement("a");
            link.id = "e2e-new-tab";
            link.href = "/settings";
            link.target = "_blank";
            link.textContent = "Open settings in a new tab";
            document.body.append(link);
          });
          const popup = context.waitForEvent("page");
          await probe.locator("#e2e-new-tab").click();
          const tab = await popup;
          await tab.waitForURL(baseURL + "/settings");
          await tab.close();
          await expect(probe).toHaveURL(baseURL + "/");
          for (const path of ["/rag-work", "/traces", "/experiments", "/submission", "/pdf",
            "/chunking", "/embedding", "/retrieval", "/artifacts", "/settings"]) {
            const response = await probe.goto(path);
            assert.equal(response.status(), 200);
            await expect(probe.locator("h1:visible")).toHaveCount(1);
            assert.equal(new URL(probe.url()).hash, "");
          }
          const pdf = "/pdf?doc=sample_manual.pdf&page=2";
          await probe.goto(pdf);
          await expect(probe.locator("h1:visible")).toHaveCount(1);
          await probe.reload();
          await expect(probe).toHaveURL(baseURL + pdf);
          await expect(probe.locator("h1:visible")).toHaveCount(1);
        } finally {
          await probe.close();
        }
      },
    );
    await step(
      "settings: save, change, clear tab key; model refresh; all themes",
      async () => {
        await go("settings");
        await page.locator("#openai-key").fill("sk-e2e-test-key");
        await click("저장", page.locator("#view-settings"));
        await expect(page.locator("#view-settings")).toContainText(
          "현재 탭에 OpenAI 키를 저장했어요.",
        );
        await click("모델 목록 갱신");
        await expect(page.locator("#view-settings")).toContainText("최근 갱신");
        await page.locator("#openai-key").fill("sk-e2e-changed");
        await click("키 변경");
        await click("지우기");
        const theme = page.getByLabel("색상 모드");
        for (const value of ["dark", "light", "system"])
          await theme.selectOption(value);
        assert.equal(await theme.inputValue(), "system");
        await page.locator("#openai-key").fill("sk-e2e-test-key");
        await click("저장", page.locator("#view-settings"));
      },
    );
    await step(
      "work: invalid creation, multiple PDFs, queued cancellation",
      async () => {
        await go("rag-work");
        const form=page.locator('#work-create');
        await expect(form.locator('[name="source_files"]')).toHaveCount(0);
        // 새 작업은 언제나 매뉴얼 전체로 시작한다 (일부 문서만 고르는 옵션은 없다)
        await expect(form.getByText('고급: 일부 문서만 고르기')).toHaveCount(0);
        await expect(page.locator("#work-name")).not.toHaveValue("");
        await page.locator("#work-name").fill("E2E main work");
        await page.locator("#work-create-submit").click();
        await page.locator("#work-run").waitFor();
        workId = new URL(page.url()).searchParams.get("work");
        assert.ok(workId,'successful creation must navigate to the created work');
        assert.deepEqual((await api('get',`/rag-work/${workId}`)).source_files.sort(),['sample_manual.pdf','second_manual.pdf']);
        await page.locator("#work-run").click();
        await expect(page.locator("#work-job-cancel")).toBeVisible();
        await page.locator("#work-job-cancel").click();
        await expect(page.locator("#work-job-message")).toContainText("취소됨");
      },
    );
    const workerLog = fs.openSync(path.join(out, "worker.log"), "w");
    worker = spawn(".venv/bin/python", ["tests/e2e/server.py", "worker"], {
      env: process.env,
      stdio: ["ignore", workerLog, workerLog],
    });
    for (const stage of ["parse", "chunking", "embed", "generation"])
      await step("work: execute " + stage, async () => {
        assert.ok(workId, "work creation required");
        await runStage(stage);
        await saveSetting("E2E " + stage);
        const picker = page.getByRole("combobox", {
          name: "저장한 설정",
          exact: true,
        });
        await picker.fill("E2E " + stage);
        await page
          .getByRole("option", { name: "E2E " + stage, exact: true })
          .click();
        if (stage === "parse") {
          await page.locator("#work-pdf-next").click();
          await expect(page.locator("#work-pdf-page")).toHaveValue("2");
          await page.locator("#work-pdf-prev").click();
          await expect(page.locator("#work-pdf-page")).toHaveValue("1");
          await page.locator("#work-pdf-page").fill("3");
          await click("이동", page.locator("#work-pdf-navigation"));
          await expect(page.locator("#work-pdf-page")).toHaveValue("3");
          await page
            .locator("#work-pdf-navigation select")
            .selectOption("second_manual.pdf");
          await expect(page.locator("#work-result")).toContainText("");
          await page.locator("#work-next:visible").click();
          await expect(page).toHaveURL(/stage=chunking/);
        }
        if (stage === "embed") {
          await page.locator("#work-next-page").click();
          await expect(page.locator("#work-page-note")).toContainText("9–");
          await page.locator("#work-prev-page").click();
          await expect(page.locator("#work-page-note")).toContainText("1–");
        }
        if (stage === "chunking") {
          await page.locator("#work-pdf-page").fill("2");
          await click("이동", page.locator("#work-pdf-navigation"));
          await page.locator("#work-result .lane-seg").first().click();
        }
      });
    for (const stage of [
      "query_embedding",
      "query",
      "dense",
      "bm25",
      "fusion",
      "rerank",
      "context",
      "prompt",
      "validation",
    ])
      await step("work: preview, save preset and apply " + stage, async () => {
        // Applying each prior setting invalidates the stored answer. Validation
        // of that answer requires a fresh real generation with those settings.
        if(stage === 'validation') {
          await go(`rag-work?work=${workId}&stage=validation`);
          const before=await api('get',`/rag-work/${workId}`);
          if(!before.completed.includes('generation')) {
            await expect(button('근거 확인 실행',page.locator('#work-stage-form'))).toBeDisabled();
            await expect(page.locator('#work-stage-form')).toContainText('답 쓰기를 먼저 끝내야');
          } else await expect(button('근거 확인 실행',page.locator('#work-stage-form'))).toBeEnabled();
          await runStage('generation');
        }
        await go(`rag-work?work=${workId}&stage=${stage}`);
        await page.locator("#work-stage-form").waitFor();
        const question = page.locator('[name="test-question"]');
        if (await question.count()) await question.fill("용지 걸림");
        if (stage === "query") {
          // The query stage deliberately shares the draft question from query_embedding.
          await page
            .locator("#work-editor .pe-add")
            .first()
            .selectOption({ index: 1 });
        }
        await expect(button("테스트 실행", page.locator("#work-stage-form"))).toBeEnabled();
        await click("테스트 실행", page.locator("#work-stage-form"));
        await expect(page.locator("#work-stage-form")).toContainText(
          "테스트 결과", { timeout: 30000 },
        );
        if (stage === "validation") {
          await expect(button("근거 확인 실행",page.locator('#work-stage-form'))).toBeEnabled();
          const validationResponse=page.waitForResponse(response=>response.url().includes('/steps/validation/preview') && response.request().postDataJSON()?.question===null);
          await click("근거 확인 실행",page.locator('#work-stage-form'));
          assert.ok((await (await validationResponse).json()).summary.status,'stored-answer validation must return a judgment');
          await expect(page.locator("#work-stage-form")).toContainText(
            "테스트 결과",
          );
        }
        await saveSetting("E2E " + stage);
        await page.locator("#work-next:visible").click();
        await expect(page.locator(".toast")).toContainText("설정 완료");
      });
    await step(
      "work: start a comparison experiment from work A and keep navigation",
      async () => {
        // Applying online settings invalidates the prior answer; generate again.
        await runStage("generation");
        await page.locator("#work-compare:visible").click();
        await expect(page).toHaveURL(url=>url.pathname==='/experiments');
        const wizard=dialog('새 실험');await expect(wizard).toContainText('고른 작업의 문서와 설정을 A로 써요');
        await wizard.locator('#exp-new-stage').selectOption('chunking');
        await click('취소',wizard);
        const copied=await api('post',`/rag-work/${workId}/reuse`,{revision:(await api('get',`/rag-work/${workId}`)).revision});
        comparisonId=copied.work_id;assert.equal(copied.comparison,null);
        await go(`rag-work?work=${workId}`);
        await page.locator("#work-back").click();
        await page
          .locator("#work-list a")
          .filter({ hasText: "E2E main work" })
          .first()
          .click();
        await page.locator("#work-steps a").nth(2).click();
        await page.locator('a[href="/settings"]').first().click();
        await page.locator('a[href="/rag-work"]').first().click();
        await page.locator("#work-list a").first().click();
        await expect(page.locator("#work-title")).toBeVisible();
      },
    );
    await step(
      "MCP: pin result, prompt copy, URL/code copy, revoke and close",
      async () => {
        await go(`rag-work?work=${workId}&stage=generation`);
        await go("settings"); const work = page.locator("#view-settings"); await work.locator("#tools-work").selectOption(workId);
        await work.getByRole('button',{name:'MCP 연결',exact:true}).click();
        const root = dialog("MCP 연결");
        await click("결과 고정", root);
        await expect(root).toContainText("결과를 고정했어요.");
        await expect(root.getByRole("region", { name: "MCP 데이터 선택 기준" })).toContainText("가장 최근");
        await expect(root).toContainText("문서: sample_manual.pdf");
        await click("MCP 조회 조건 복사", root);
        const scopeText = await poll(() => page.evaluate(() => navigator.clipboard.readText()), (text) => text.includes("snapshot_ids="));
        assert.ok(scopeText.includes("snapshot_id: pin_"));
        await expect(button("프롬프트 복사", root)).toBeEnabled();
        await click("프롬프트 복사", root);
        await poll(
          () => page.evaluate(() => navigator.clipboard.readText()),
          (text) => text.length > 10,
        );
        await click("MCP 주소 복사", root);
        await poll(
          () => page.evaluate(() => navigator.clipboard.readText()),
          (text) => /e2e-mcp/.test(text),
        );
        await click("승인 코드 발급", root);
        await click("일회용 승인 코드 복사", root);
        await poll(
          () => page.evaluate(() => navigator.clipboard.readText()),
          (text) => text.length >= 30 && !text.includes("https"),
        );
        await click("연결 해제", root);
        await click("취소", dialog("MCP 연결 해제"));
        await click("연결 해제", root);
        await click("연결 해제", dialog("MCP 연결 해제"));
        await expect(root).toContainText("모든 MCP 연결을 해제했어요.");
        await click("닫기", root);
      },
    );
    await step(
      "work: rerun confirmation, cancel and PDF figures/internal links",
      async () => {
        await go(`rag-work?work=${comparisonId}&stage=parse&page=2`);
        await page.locator("#work-run").click();
        await click("취소", dialog("단계 다시 실행"));
        await page.locator("#work-run").click();
        await click("다시 실행", dialog("단계 다시 실행"));
        await poll(
          () => api("get", "/rag-work/" + comparisonId),
          (w) => w.job?.status === "done",
        );
        await go(`rag-work?work=${comparisonId}&stage=parse&page=2`);
        const links = page.locator('#work-result section[aria-label="PDF 내부 링크"]');
        await links.getByRole("button").first().click();
        await expect(page.locator("#work-pdf-page")).toHaveValue("3");
        await page.locator("#work-pdf-page").fill("2");
        await click("이동", page.locator("#work-pdf-navigation"));
        await page.locator(".pdf-figure-thumb").first().click();
        await expect(page.locator("dialog[open] img")).toBeVisible();
        await click("닫기", page.locator("dialog[open]"));
      },
    );
    await step(
      "PDF: create version, save setting, result pages and existing version",
      async () => {
        await go("pdf");
        await click("고급: 이 단계만 따로 만들기", page.locator("#main-content > div:not([hidden]) .page-head"));
        let root = dialog("문서 읽기");
        await root.getByLabel("별칭", { exact: true }).fill("E2E pdf alias");
        await saveSetting("E2E PDF dialog", root, "파싱 설정 저장");
        await startData("pdf", "문서 읽기 실행", root);
        pdfVersion = (await dataRecord("pdf")).record_id;
        await go(`pdf?version=${pdfVersion}&kind=version`);
        root = dialog("문서 읽기 결과");
        await click("다음 쪽", root);
        await expect(root.locator('[name="page"]')).toHaveValue("2");
        await click("이전 쪽", root);
        await expect(root.locator('[name="page"]')).toHaveValue("1");
        await root.locator('[name="page"]').fill("4");
        await click("이동", root);
        await expect(root.locator('[name="page"]')).toHaveValue("4");
        await expect(root.locator(".result-settings")).toContainText("파싱 설정");
        await click("닫기", root);
        await click("고급: 이 단계만 따로 만들기", page.locator("#main-content > div:not([hidden]) .page-head"));
        root = dialog("문서 읽기");
        await expect(button("기존 버전 열기", root)).toBeVisible();
        await click("기존 버전 열기", root);
        await expect(dialog("문서 읽기 결과")).toBeVisible();
        await click("닫기", dialog("문서 읽기 결과"));
      },
    );
    await step(
      "chunking: source picker, direct editor actions, save and run",
      async () => {
        await go("chunking");
        await click("고급: 이 단계만 따로 만들기", page.locator("#main-content > div:not([hidden]) .page-head"));
        const root = dialog("조각 나누기");
        await openSourcePicker(root);
        await root.locator('[name="chunk-source"]').first().check();
        await root.getByLabel("직접 설정", { exact: true }).check();
        await click("＋ 하위 계층 추가", root);
        await expect(button("계층 빼기", root).last()).toBeEnabled();
        await button("계층 빼기", root).last().click();
        const add = root.locator(".pe-add").first();
        await add.selectOption("recursive");
        await button("아래로", root).first().click();
        await button("위로", root).nth(1).click();
        await root
          .getByRole("button", { name: /번째 단계 빼기/ })
          .last()
          .click();
        await root.getByLabel("별칭", { exact: true }).fill("E2E chunking alias");
        await saveSetting("E2E chunk dialog", root, "청킹 설정 저장");
        await startData("chunking", "조각 나누기 실행", root);
        chunkVersion = (await dataRecord("chunking")).record_id;
        await go(`chunking?kind=version&version=${chunkVersion}`);
        await dialog("조각 나누기 결과").locator(".chunk-row-select").first().click();
        await expect(dialog("조각 나누기 결과").locator("mark")).toBeVisible();
        await click("닫기", dialog("조각 나누기 결과"));
      },
    );
    await step(
      "embedding: source selection, hash default, full vector show/hide",
      async () => {
        await go("embedding");
        await click("고급: 이 단계만 따로 만들기", page.locator("#main-content > div:not([hidden]) .page-head"));
        const root = dialog("검색용 변환·색인");
        await openSourcePicker(root);
        await root.locator('[name="embedding-chunk-source"]').first().check();
        await root
          .getByRole("combobox", { name: "임베딩 공급자", exact: true })
          .selectOption("hash");
        await root.getByLabel("별칭", { exact: true }).fill("E2E embedding alias");
        await saveSetting("E2E embed dialog", root, "임베딩 설정 저장");
        await startData("embedding", "검색용 변환·색인 실행", root);
        embedVersion = (await dataRecord("embedding")).record_id;
        await go(`embedding?kind=version&version=${embedVersion}`);
        const result = dialog("검색용 변환 결과");
        await click("전체 벡터 값 보기", result);
        await expect(result.locator(".embedding-vector-values")).toContainText(
          ",",
        );
        await click("전체 벡터 값 닫기", result);
        await result.locator(".embedding-result-chunks button").nth(1).click();
        await click("닫기", result);
      },
    );
    for (const mode of ["chunking", "embedding"])
      await step(
        "retrieval: " + mode + " search, match and source links",
        async () => {
          await go("retrieval");
          await click("고급: 이 단계만 따로 만들기", page.locator("#main-content > div:not([hidden]) .page-head"));
          const root = dialog("찾아보기");
          await root
            .getByRole("combobox", { name: "검색 방식", exact: true })
            .selectOption(mode);
          await openSourcePicker(root);
          await root.locator('[name="retrieval-source"]').first().check();
          await root
            .getByLabel("질문", { exact: true })
            .fill("용지 걸림 " + mode);
          await root.getByLabel("별칭", { exact: true }).fill(`E2E search ${mode} alias`);
          await startData("search", "찾아보기 실행", root);
          searchVersion = (await dataRecord("search")).record_id;
          await go(`retrieval?kind=preview&version=${searchVersion}`);
          await expect(dialog("저장된 검색 결과")).toContainText("용지 걸림");
          await click("닫기", dialog("저장된 검색 결과"));
        },
      );
    for (const view of ["pdf", "chunking", "embedding", "retrieval"])
      await step("catalog filters: " + view, () => catalogFilters(view));
    await step(
      "experiments: dataset run, quick config, results, judgement and sorting",
      async () => {
        const template = await api("post", "/experiments", {
          name: "E2E template",
          owner: "E2E",
          dataset: "smoke",
          config,
          enqueue: false,
        });
        await go("experiments");
        await page.locator("#exp-refresh").click();
        await page.locator("#exp-new").click();
        const create = dialog("새 실험");
        await create.getByLabel("기존 실험에서 시작").check();
        await page.locator("#exp-new-base").selectOption(template.experiment_id);
        await create.locator("#exp-wizard-next").click();
        await page.locator("#exp-new-dataset").selectOption("smoke");
        await create.locator("#exp-wizard-next").click();
        await expandAdvanced(create);
        await create.getByLabel(/A만 실행/).check();
        await page.locator("#exp-new-generate").check();
        await page.locator("#exp-new-name").fill("E2E dataset");
        await expect(page.locator("#exp-plan-preview")).toContainText("새로 실행");
        await page.locator("#exp-new-submit").click();
        await page.waitForURL(/exp=/);
        experimentId = new URL(page.url()).searchParams.get("exp");
        await poll(
          () => api("get", "/experiments/" + experimentId),
          (x) => x.experiment.status === "done",
        );
        await page.locator("#exp-refresh").click();
        await expect(page.locator("#exp-results-tbody tr")).toHaveCount(2);
        for (const name of ["정답", "오답", "미판정"]) {
          await button(
            name,
            page.locator("#exp-results-tbody tr").first(),
          ).click();
          await expect(
            button(name, page.locator("#exp-results-tbody tr").first()),
          ).toHaveAttribute("aria-pressed", "true");
        }
        for (const key of ["idx", "rank", "validation", "latency", "judge"])
          await page.locator(`[data-sort="${key}"]`).click();
        for (const value of [
          "miss",
          "citation",
          "unjudged",
          "wrong",
          "right",
          "",
        ])
          await page.locator("#exp-result-filter").selectOption(value);
        await page.locator("#exp-clone-btn").click();
        await expect(dialog("새 실험 · E2E dataset 기준")).toBeVisible();
        await click("취소", dialog("새 실험 · E2E dataset 기준"));
        await page.locator("#exp-search").fill("missing");
        await expect(
          page.locator('[aria-label="실험 목록"] .selectable-list button'),
        ).toHaveCount(0);
        await page.locator("#exp-search").fill("");
        for (const value of ["name", "hit5", "recent"])
          await page.locator("#exp-sort").selectOption(value);
        await page.locator("#exp-dataset-filter").selectOption("smoke");
      },
    );
    await notesScenarios();
    await step(
      "experiments: comparison A/B run and answer dialog",
      async () => {
        await api("post", "/stage-settings", {
          stage: "chunking",
          name: "E2E alternate chunks",
          config: {
            levels: [
              {
                name: "chunk",
                steps: [{ op: "recursive", params: { size: 80, overlap: 10 } }],
              },
            ],
          },
        });
        await go("experiments");
        await page.reload();
        await page.locator("#exp-new").click();
        const create = dialog("새 실험");
        await page.locator("#exp-new-stage").selectOption("chunking");
        await page.locator("#exp-new-value-search").fill("E2E alternate chunks");
        await page.getByRole("option", {name:"E2E alternate chunks",exact:true}).click();
        await create.locator("#exp-wizard-next").click();
        await create.getByLabel(/질문 직접 입력/).check();
        await page.locator("#exp-new-questions").fill("용지 걸림\nTS-05 오류");
        await create.locator("#exp-wizard-next").click();
        await expandAdvanced(create);
        await page.locator("#exp-a-embed-search").fill("E2E embed");
        await page.getByRole("option", {name:"E2E embed",exact:true}).click();
        await page.locator("#exp-new-name").fill("E2E pair");
        await expect(page.locator("#exp-plan-preview")).toContainText("B에서 바뀌는 단계 · 조각 나누기");
        await page.locator("#exp-new-submit").click();
        await page.waitForURL(/exp=/);
        const exp = new URL(page.url()).searchParams.get("exp");
        await poll(
          () => api("get", "/experiments/" + exp),
          (x) => x.experiment.status === "done",
        );
        await page.locator("#exp-refresh").click();
        const viewport = page.viewportSize();
        try {
          for (const width of [1440, 900, 390]) {
            await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
            await assertExperimentFits(page);
            await clickReachable(button("답변 나란히 보기").first());
            await expect(dialog("답변 비교")).toContainText("A ·");
            await click("닫기", dialog("답변 비교"));
          }
        } finally { await page.setViewportSize(viewport); }
        await page.locator("#exp-new").click();
        await click("취소", dialog("새 실험"));
      },
    );
    await step("form geometry: five dialogs, controls and combobox in both themes and widths",
      () => formScenarios({ page, go, click, dialog }));
    await aliasScenarios();
    await extendedScenarios();
    await tracesScenarios();
    await artifactsScenarios();
    await submissionScenarios();
    await recoveryScenarios();
    await learningScenarios({step,page,go,api,poll,config});
    await beginnerScenarios({ step, page, go, api, poll, config });
    await jobsScenarios({page,go,step,api});
    await uxScenarios({page,go,step,api});
    await uxRound2Scenarios({page,go,step,api});
    await uxRound3Scenarios({page,step,api});
    await yLabScenarios({page,go,step,api,poll});
    await zScenarios({page,go,step,api,poll});
    await workExperimentScenarios({step,page,go,api,poll,config});
    await step("rename work and experiment records", async () => {
      const work = await api("post", "/rag-work", { name: "원래 작업", source_file: "sample_manual.pdf" });
      const exp = await api("post", "/experiments", { name: "원래 실험", owner: "local", dataset: "smoke",
        config, enqueue: false, generate: false });
      for (const [label, route, title, width] of [
        ["작업", `rag-work?work=${work.work_id}`, "#work-title", 390],
        ["실험", `experiments?exp=${exp.experiment_id}`, "#exp-detail-title", 1440],
      ]) {
        await page.setViewportSize({ width, height: 900 });
        await go(route);
        await page.getByRole("button", { name: label + " 이름 변경" }).click();
        const dialog = page.getByRole("dialog", { name: label + " 이름 변경" });
        const input = dialog.getByRole("textbox", { name: label + " 이름" });
        await expect(input).toBeFocused();
        await input.fill("  ");
        await expect(dialog.getByRole("button", { name: "저장", exact: true })).toBeDisabled();
        await input.fill("이름 변경 검증 " + label);
        await input.press("Enter");
        await expect(dialog).not.toBeVisible();
        await expect(page.locator(title)).toContainText("이름 변경 검증 " + label);
        await page.reload();
        await expect(page.locator(title)).toContainText("이름 변경 검증 " + label);
        await page.getByRole("button", { name: label + " 이름 변경" }).click();
        await input.fill("취소할 수정");
        await dialog.getByRole("button", { name: "취소", exact: true }).click();
        await expect(page.locator(title)).toContainText("이름 변경 검증 " + label);
      }
      await page.setViewportSize({ width: 1440, height: 1000 });
    });
    await homeScenarios({ step, page, go, api, poll });
    await reviewScenarios({step,page,go,api,poll});
    await step(
      "responsive: mobile navigation, work layout and all screens",
      async () => {
        await page.setViewportSize({ width: 390, height: 844 });
        for (const view of [
          "home",
          "rag-work",
          "traces",
          "jobs",
          "experiments",
          "submission",
          "pdf",
          "chunking",
          "embedding",
          "retrieval",
          "artifacts",
          "settings",
        ]) {
          await go(view);
          await expect(page.locator("h1:visible")).toHaveCount(1);
          assert.ok(
            await page.evaluate(
              () =>
                document.documentElement.scrollWidth <= window.innerWidth + 2,
            ),
            view + " overflows",
          );
        }
        await go(`rag-work?work=${workId}&stage=generation`);
        await page.screenshot({
          path: path.join(out, "mobile-work.png"),
          fullPage: true,
        });
        await page.setViewportSize({ width: 1440, height: 1000 });
      },
    );
    await step(
      "error states: missing work, missing PDF and retry",
      async () => {
        await go("rag-work?work=missing");
        await expect(page.locator("#work-status")).not.toBeEmpty();
        await go("pdf?doc=missing.pdf");
        const pdf=dialog('원본 PDF'),error=pdf.getByRole('alert');
        await expect(error).toBeVisible();
        await expect(error).toContainText('원본 문서를 읽지 못했어요');
        await expect(error.getByRole('link',{name:'문서 읽기 확인하기',exact:true})).toHaveAttribute('href','/pdf');
        const header=await pdf.locator('.modal-head').boundingBox(),box=await error.boundingBox();
        assert.ok(box.y>=header.y+header.height,'error feedback must stay below the dialog header and close button');
        await click("다시 시도", dialog("원본 PDF"));
        await expect(error).toBeVisible();
        await expect(error).toContainText('원본 문서를 읽지 못했어요');
        await click("닫기", dialog("원본 PDF"));
      },
    );
    await step("work data sources: select saved PDF, chunk and embedding results", async () => {
      await go("rag-work");
      const files = ["sample_manual.pdf", "second_manual.pdf"];
      const refs = {};
      for (const filename of files) {
        let source;
        for (const [stage, settings] of [
          ["pdf", { filename, parse: { op: "pymupdf", params: { extract_images: false } } }],
          ["chunking", { chunking: config.chunking }],
          ["embedding", { embed: { op: "hash", params: { dim: 16 } } }],
        ]) {
          const alias = `Reuse ${stage} ${filename}`;
          const job = await api("post", `/data/versions/${stage}`, {
            ...settings, ...(source ? { source } : {}), alias,
          });
          const completed = await poll(() => api("get", `/data/versions/jobs/${job.job_id}`), (value) => value.status === "done");
          refs[`${stage}:${filename}`] = { ...completed.result, alias };
          source = completed.result;
        }
      }
      const work = await api("post", "/rag-work", { source_files: files, name: "Reuse data results" });
      for (const [stage, dataStage] of [["parse", "pdf"], ["chunking", "chunking"], ["embed", "embedding"]]) {
        await go(`rag-work?work=${work.work_id}&stage=${stage}`);
        await page.getByLabel("데이터 탭 결과 사용", { exact: true }).check();
        const use = page.locator("#work-use-data");
        await expect(use).toBeDisabled();
        for (const filename of files) {
          const ref=refs[`${dataStage}:${filename}`];
          await page.locator('[data-picker-name="work-data-source"]').getByRole('searchbox').fill(ref.alias);
          const checkbox=page.locator(`[name="work-data-source"][data-record="${ref.record_id}"]`);
          await expect(checkbox).toBeVisible();
          await expect(checkbox.locator('..')).toContainText(filename);
          await checkbox.check();
        }
        await expect(use).toBeEnabled();
        const posted = page.waitForResponse((response) => response.request().method() === "POST"
          && new URL(response.url()).pathname.endsWith(`/steps/${stage}/start`));
        await use.click();
        const job = await json(await posted);
        const current = await poll(() => api("get", `/rag-work/${work.work_id}`),
          (value) => value.job?.job_id === job.job_id && value.job.status === "done");
        assert.ok(current.completed.includes(stage));
        await expect(page.locator("#work-run")).toBeVisible();
        const detail = await api("get", `/rag-work/${work.work_id}/steps/${stage}?preview=true`);
        assert.equal(detail.result.summary.sources.length, 2);
        assert.ok(detail.result.rows.length);
        if (stage === "embed") assert.equal(detail.result.summary.reused_vectors, true);
      }
      await page.screenshot({ path: path.join(out, "work-data-sources.png"), fullPage: true });
      await page.setViewportSize({ width: 390, height: 844 });
      await page.getByLabel("데이터 탭 결과 사용", { exact: true }).check();
      await expect(page.getByRole("checkbox").first()).toBeVisible();
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      await page.screenshot({ path: path.join(out, "work-data-sources-mobile.png"), fullPage: true });
      await page.setViewportSize({ width: 1440, height: 1000 });
    });
    await step("external analysis: paste JSON, validate, parse and import chunks", async () => {
      const text = "1. 후면 덮개를 엽니다.\n2. 새 토너를 넣습니다.";
      const content = JSON.stringify({ pages: [{ source_file: "sample_manual.pdf", pdf_page: 2,
        blocks: [{ kind: "procedure", text, applicable_models: ["MFC-A100DW"] }] }] });
      await go("pdf");
      await click("고급: 이 단계만 따로 만들기", page.locator("#main-content > div:not([hidden]) .page-head"));
      let root = dialog("문서 읽기");
      await root.locator("#pdf-parse-document").selectOption("sample_manual.pdf");
      await root.locator("#pdf-parse-parser").selectOption("manual");
      await expect(root.locator('.option-examples .example-summary')).toContainText('외부에서 분석한 결과를 가져와요');
      await expect(root.locator('.option-examples .status-text.error')).toHaveCount(0);
      await expandAdvanced(root);
      const field = root.getByRole("textbox", { name: "PDF 분석 결과 (JSON)", exact: true });
      await expect(button("문서 읽기 실행", root)).toBeDisabled();
      await click("입력 예시 넣기", root);
      await expect(field).toHaveValue(/"pages"/);
      await field.fill("{");
      await root.getByLabel("별칭", { exact: true }).focus();
      await expect(field).toHaveAttribute("aria-invalid", "true");
      await expect(button("문서 읽기 실행", root)).toBeDisabled();
      await field.fill(content);
      const parsed = await startData("pdf", "문서 읽기 실행", root);
      const saved = await api("get", `/labs/history/pdf/result?kind=version&record_id=${parsed.job_id}&pdf_page=2`);
      assert.ok(saved.result.rows.some((row) => row.text.includes("새 토너")));
      if (await dialog("문서 읽기 결과").isVisible().catch(() => false)) await click("닫기", dialog("문서 읽기 결과"));
      await go("chunking");
      await click("고급: 이 단계만 따로 만들기", page.locator("#main-content > div:not([hidden]) .page-head"));
      root = dialog("조각 나누기");
      await openSourcePicker(root);
      await root.locator('[name="chunk-source"]').first().check();
      await root.getByLabel("직접 설정", { exact: true }).check();
      const op = root.locator(".pe-steps select.pe-op").first();
      await expect(op.locator('option[value="structured"]')).toHaveCount(1);
      await expect(op.locator('option[value="merge_scoped"]')).toHaveCount(1);
      await op.selectOption("manual");
      await expandAdvanced(root);
      await root.getByRole("textbox", { name: "조각 목록 (JSON)", exact: true }).fill(JSON.stringify({
        chunks: [{ source_file: "sample_manual.pdf", pdf_page: 2, text }],
      }));
      await root.getByLabel("선택하지 않은 본문 유지", { exact: true }).uncheck();
      const chunked = await startData("chunking", "조각 나누기 실행", root);
      const result = await api("get", `/data/versions/chunking/result?kind=version&record_id=${chunked.job_id}`);
      assert.equal(result.rows.length, 1);
      assert.equal(result.rows[0].text, text);
      assert.deepEqual(result.rows[0].pdf_pages, [2]);
      await page.screenshot({ path: path.join(out, "external-analysis.png"), fullPage: true });
    });
    await step("team history: teammate result opens and offers reuse instead of editing", async () => {
      const work = await json(await page.request.post("/test-only/team-history-fixture"));
      await sharedWorkScenario(work, "공용 이력 작성자");
    });
  } finally {
    if (worker) worker.kill("SIGTERM");
    fs.writeFileSync(
      path.join(out, "events.json"),
      JSON.stringify(events, null, 2),
    );
    fs.writeFileSync(
      path.join(out, "seen.json"),
      JSON.stringify([...seen.values()], null, 2),
    );
    fs.writeFileSync(
      path.join(out, "browser-errors.json"),
      JSON.stringify({ errors, responses }, null, 2),
    );
    const inventory = JSON.parse(
      fs.readFileSync(path.join(out, "inventory.json")),
    );
    const clicked = new Set(
      events.filter((e) => e.type === "click").map((e) => e.source),
    );
    const observed = new Set([...seen.values()].map((e) => e.source));
    fs.writeFileSync(
      path.join(out, "controls.json"),
      JSON.stringify(
        inventory.map((i) => ({
          ...i,
          observed: observed.has(i.id),
          interacted: clicked.has(i.id),
        })),
        null,
        2,
      ),
    );
    await browser.close();
    console.log(
      JSON.stringify({
        passed: results.filter((r) => r.status === "passed").length,
        failed: results.filter((r) => r.status === "failed").length,
        browserErrors: errors.length,
        artifacts: out,
      }),
    );
    const expected = (r) =>
      (r.status === 422 &&
        r.scenario ===
          "work: invalid creation, multiple PDFs, queued cancellation" &&
        r.path === "/api/rag-work") ||
      ([409, 503].includes(r.status) &&
        r.scenario.startsWith("notes:") &&
        r.path.endsWith("/note")) ||
      ([404, 503].includes(r.status) && r.scenario.startsWith("recovery:")) ||
      (r.status === 503 && r.scenario.startsWith("recovery buttons:")) ||
      (r.status === 404 && r.scenario.startsWith("error states:")) ||
      (r.status === 503 && r.scenario === "beginner: default work journey, failure station and resume" && /\/steps\/parse\/start$/.test(r.path)) ||
      ([401, 404].includes(r.status) &&
        r.scenario.startsWith("Google session: two-owner"));
    const unexpected = responses.filter((r) => !expected(r));
    fs.writeFileSync(
      path.join(out, "unexpected-responses.json"),
      JSON.stringify(unexpected, null, 2),
    );
    if (
      results.some((r) => r.status === "failed") ||
      errors.length ||
      unexpected.length
    )
      process.exitCode = 1;
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});

async function notesScenarios() {
  await step(
    "notes: all fields, causes, evidence, save, history and close",
    async () => {
      await go("experiments?exp=" + experimentId);
      await page.locator("#exp-note-edit").click();
      for (const [id, value] of [
        ["note-author", "E2E tester"],
        ["note-observed", "관찰"],
        ["note-unexpected", "차이"],
        ["note-rationale", "근거"],
        ["note-next-plan", "후속 계획"],
      ])
        await page.locator("#" + id).fill(value);
      await page.locator("#note-verdict").selectOption("success");
      await page.locator("#note-decision").selectOption("adopt");
      await page.locator("#note-revalidate").selectOption("true");
      await click("원인 추가");
      await button("빼기").first().click();
      await click("원인 추가");
      await click("실행·Trace 근거");
      await click("지표 근거");
      await click("검색 결과·기타");
      // Remove incomplete evidence rows, exercising both editor removal paths.
      for (let i = 0; i < 3; i++) await button("빼기").last().click();
      await page.locator("#exp-note-save").click();
      await expect(page.locator("#exp-note-state")).toContainText("저장 완료");
      await click("닫기", page.locator("#exp-note-form"));
      await page.locator("#exp-note-edit").click();
      await page.locator("#note-observed").fill("변경 취소할 내용");
      await click("변경 취소", page.locator("#exp-note-form"));
      const confirm = page.getByRole("dialog").last();
      if (await confirm.isVisible())
        await confirm.locator(".modal-foot button").last().click();
    },
  );
  await step(
    "notes: restored draft discard, both conflict choices and save retry",
    async () => {
      await go("experiments?exp=" + experimentId);
      if (await page.locator("#exp-note-edit").isVisible())
        await page.locator("#exp-note-edit").click();
      await page.locator("#note-observed").fill("restored draft");
      await page.reload();
      await expect(page.locator("#exp-note")).toContainText(
        "초안을 이 브라우저에서 복원했어요.",
      );
      await click("초안 버리기");
      await page.locator("#exp-note-edit").click();
      const notePath = "/experiments/" + experimentId + "/note";
      for (const keep of [true, false]) {
        await page.locator("#note-observed").fill("mine-" + keep);
        const server = (await api("get", notePath)).note;
        await api("put", notePath, {
          ...server.content,
          observed_result: "server-" + keep,
          author: "Concurrent",
          base_revision: server.revision,
          request_id: "e2e-conflict-" + keep,
        });
        await page.locator("#exp-note-save").click();
        await expect(page.locator("#exp-note-state")).toContainText(
          "저장 충돌",
        );
        await click(
          keep
            ? "내 내용으로 다시 저장"
            : "서버 내용으로 바꾸기 (내 초안 버림)",
        );
        if (keep)
          await expect(page.locator("#exp-note-state")).toContainText(
            "저장 완료",
          );
        else
          await expect(page.locator("#note-observed")).toHaveValue(
            "server-false",
          );
      }
      await page.locator("#note-observed").fill("retry content");
      await page.route(
        "**/api" + notePath,
        async (route) => {
          if (route.request().method() === "PUT")
            await route.fulfill({
              status: 503,
              json: { detail: "E2E transient" },
            });
          else await route.continue();
        },
        { times: 1 },
      );
      await page.locator("#exp-note-save").click();
      await expect(page.locator("#exp-note-state")).toContainText("저장 실패");
      await page.locator("#exp-note-save").click();
      await expect(page.locator("#exp-note-state")).toContainText("저장 완료");
      await expect(page.locator(".note-history li").first()).toBeVisible();
      await click("닫기", page.locator("#exp-note-form"));
    },
  );
  for (const storage of [true, false])
    await step(
      "notes: edits during delayed save; draft storage " + storage,
      async () => {
        await go("experiments?exp=" + experimentId);
        if (!storage)
          await page.evaluate(() => {
            window.e2eOriginalStorage = Storage.prototype.setItem;
            Storage.prototype.setItem = function (key, value) {
              if (key.startsWith("rag-exp-note-draft:"))
                throw new Error("E2E storage blocked");
              return window.e2eOriginalStorage.call(this, key, value);
            };
          });
        await page.locator("#exp-note-edit").click();
        await page.locator("#note-author").fill("E2E race tester");
        await page.locator("#note-observed").fill("before delayed save");
        let commit, release;
        const committed = new Promise((resolve) => {
          commit = resolve;
        });
        const held = new Promise((resolve) => {
          release = resolve;
        });
        await page.route(
          `**/api/experiments/${experimentId}/note`,
          async (route) => {
            const response = await route.fetch();
            commit();
            await held;
            await route.fulfill({ response });
          },
          { times: 1 },
        );
        await page.locator("#exp-note-save").click();
        await Promise.race([
          committed,
          new Promise((_, reject) =>
            setTimeout(
              () => reject(new Error("Save request was not committed")),
              10000,
            ),
          ),
        ]);
        await page
          .locator("#note-observed")
          .fill("edited while saving " + storage);
        await page.locator("#note-unexpected").fill("retained concurrent edit");
        await expect(page.locator("#exp-note-save")).toBeDisabled();
        release();
        await expect(page.locator("#exp-note-state")).toContainText("작성 중");
        await page.locator("#exp-note-save").click();
        await expect(page.locator("#exp-note-state")).toContainText(
          "저장 완료",
        );
        const note = (await api("get", `/experiments/${experimentId}/note`))
          .note;
        assert.equal(
          note.content.observed_result,
          "edited while saving " + storage,
        );
        assert.equal(note.content.unexpected, "retained concurrent edit");
        if (!storage)
          await page.evaluate(() => {
            Storage.prototype.setItem = window.e2eOriginalStorage;
          });
        await click("닫기", page.locator("#exp-note-form"));
      },
    );
  await step(
    "notes: docked editor, evidence from results table and keyboard save",
    async () => {
      await go("experiments?exp=" + experimentId);
      await page.locator("#exp-note-edit").click();
      const dock = page.locator("#exp-note-dock");
      await expect(dock.locator("#exp-note-form")).toBeVisible();
      await expect(page.locator('[aria-label="실험 목록"]').first()).toBeHidden();
      assert.ok(
        await page.evaluate(() => Boolean(document.activeElement?.closest("#exp-note-form"))),
        "opening the editor focuses its first field",
      );
      const items = dock.locator(".note-item");
      const before = await items.count();
      const row = page.locator("#exp-results-tbody tr").first();
      await click("근거로 추가", row);
      await expect(items).toHaveCount(before + 1);
      await expect(button("근거에 추가됨", row)).toBeDisabled();
      assert.ok(
        await items.last().locator("textarea").evaluate((node) => node === document.activeElement),
        "the new evidence note is focused",
      );
      await page.keyboard.type("결과 표에서 붙인 근거");
      await page.screenshot({ path: path.join(out, "exp-note-docked.png") });
      if (await page.locator("#note-author").isVisible())
        await page.locator("#note-author").fill("E2E dock tester");
      // 폼 밖(결과 표)에 초점이 있어도 단축키로 기록을 저장한다
      await page.locator('[data-sort="rank"]').focus();
      await page.keyboard.press("Control+s");
      await expect(page.locator("#exp-note-state")).toContainText("저장 완료");
      // 저장 직후에도 방금 저장한 내용이 그대로 보여야 한다 (이전 기록으로 잠깐 되돌아가면 그 위에 고쳐 쓰게 된다)
      await expect(items.last().locator("textarea")).toHaveValue("결과 표에서 붙인 근거", { timeout: 300 });
      const note = (await api("get", `/experiments/${experimentId}/note`)).note;
      assert.ok(note.content.evidence.some((item) => item.kind === "run" && item.note === "결과 표에서 붙인 근거"));

      // 초안을 남겨 두고 편집 패널만 닫으면 실험 목록이 돌아오고, 다시 열어 이어서 쓴다
      await page.locator("#note-observed").fill("parked draft");
      await click("초안 두고 닫기", page.locator("#exp-note-form"));
      await expect(dock).toHaveCount(0);
      await expect(page.locator('[aria-label="실험 목록"]').first()).toBeVisible();
      await expect(page.locator("#exp-note-state")).toContainText("저장 안 된 초안");
      await expect(page.locator("#exp-note-edit")).toBeFocused();
      await page.locator("#exp-note-edit").click();
      await expect(page.locator("#note-observed")).toHaveValue("parked draft");
      await click("변경 취소", page.locator("#exp-note-form"));
      await expect(page.locator("#exp-note-edit")).toBeVisible();
      await page.locator("#exp-note-edit").click();
      await click("닫기", page.locator("#exp-note-form"));
      await expect(dock).toHaveCount(0);
      await expect(page.locator("#exp-results-tbody .evidence-btn")).toHaveCount(0);

      // 편집 중인 채로 다른 화면에 가면 Ctrl+S 가 숨은 기록을 저장하지 않는다
      await page.locator("#exp-note-edit").click();
      await page.locator("#note-observed").fill("hidden draft");
      let notePuts = 0;
      const countPut = (request) => {
        if (request.method() === "PUT" && new URL(request.url()).pathname.endsWith("/note")) notePuts++;
      };
      page.on("request", countPut);
      await go("settings");
      await page.keyboard.press("Control+s");
      await page.waitForTimeout(500);
      page.off("request", countPut);
      assert.equal(notePuts, 0);
      await go("experiments?exp=" + experimentId);
      await expect(page.locator("#note-observed")).toHaveValue("hidden draft");
      await click("변경 취소", page.locator("#exp-note-form"));

      const viewport = page.viewportSize();
      try {
        for (const width of [1440, 900, 390]) {
          await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
          await assertExperimentFits(page);
          await clickReachable(page.locator("#exp-note-edit"));
          if (width <= 900) {
            await expect(page.locator("#exp-note #exp-note-form")).toBeVisible();
            await expect(dock).toHaveCount(0);
          } else await expect(dock.locator("#exp-note-form")).toBeVisible();
          await assertExperimentFits(page);
          await click("닫기", page.locator("#exp-note-form"));
        }
      } finally { await page.setViewportSize(viewport); }
    },
  );
  await step(
    "experiments: section nav, filtered-out selection, grouped pickers and clone",
    async () => {
      await go("experiments?exp=" + experimentId);
      const title = await page.locator("#exp-detail-title").textContent();
      await click("문항별 결과", page.locator(".detail-nav"));
      await expect(page.locator("#exp-results-wrap")).toBeInViewport();
      await page.screenshot({ path: path.join(out, "exp-detail.png") });
      await page.locator("#exp-search").fill("no-such-experiment-zz");
      await expect(page.locator(".list-hidden")).toBeVisible();
      await expect(page.locator("#exp-detail-title")).toHaveText(title);
      await click("필터 지우기");
      await expect(page.locator(".list-hidden")).toHaveCount(0);
      await expect(page.locator("#exp-search")).toHaveValue("");
      assert.ok((await page.locator("#exp-compare-select optgroup").count()) > 0, "comparison picker groups experiments");
      await page.locator("#exp-clone-btn").click();
      const clone = page.getByRole("dialog").last();
      await clone.locator("#exp-wizard-next").click();
      await clone.locator("#exp-wizard-next").click();
      await expect(clone.locator("textarea#exp-new-expected")).toBeVisible();
      await expect(clone.locator("textarea#exp-new-falsification")).toBeVisible();
      await click("취소", clone);
    },
  );
}

async function aliasScenarios() {
  await step("aliases: creation names, existing automatic names and source pickers", async () => {
    for (const [stage, view, id, alias] of [["pdf", "pdf", pdfVersion, "E2E pdf alias"],
      ["chunking", "chunking", chunkVersion, "E2E chunking alias"],
      ["embedding", "embedding", embedVersion, "E2E embedding alias"],
      ["search", "retrieval", searchVersion, "E2E search embedding alias"]]) {
      assert.ok(id,`${stage}: creation scenario must provide a real result ID`);
      await go(view);
      const screen = page.locator(`#view-${view}`);
      await screen.getByRole("searchbox",{name:"버전 검색",exact:true}).fill(alias);
      const row = screen.locator(`.version-card[data-record="${id}"]`).first();
      const detail = await openVersionDetails(row);
      await expect(detail.locator(".version-alias")).toHaveText(alias);
      await expect(detail.locator(".version-alias")).toBeVisible();
      assert.equal(await screen.getByRole("button", {name: "별칭 지정", exact: true}).count(), 0);
      await detail.locator(".card-open-result").click();
      await expect.poll(()=>new URL(page.url()).searchParams.get('version')).toBe(id);
      const result=page.getByRole('dialog',{name:({pdf:'문서 읽기 결과',chunking:'조각 나누기 결과',embedding:'검색용 변환 결과',search:'저장된 검색 결과'})[stage],exact:true});
      await expect(result.locator('.version-lineage')).toBeVisible();
      await expect(result.locator('details')).toHaveCount(0);
      await click("닫기", page.getByRole("dialog"));
      const records = await api("get", `/data/versions/${stage}?limit=100`);
      assert.ok(records.records.every(record => record.alias));
    }
    for (const [view, title, alias, method] of [["chunking", "조각 나누기", "pdf"], ["embedding", "검색용 변환·색인", "chunking"],
      ["retrieval", "찾아보기", "chunking", "chunking"], ["retrieval", "찾아보기", "embedding", "embedding"]]) {
      await go(view);
      await click("고급: 이 단계만 따로 만들기",page.locator(`#view-${view} .page-head`));
      const root = dialog(title);
      if (method) await root.getByRole("combobox", { name: "검색 방식", exact: true }).selectOption(method);
      await openSourcePicker(root);
      await root.getByRole("searchbox").fill(`E2E ${alias} alias`);
      const radio = root.locator(".version-picker-options").getByRole("radio");
      await expect(radio).toHaveCount(1);
      const chosenId=await radio.getAttribute('data-record');
      await radio.check();
      await expect(root.locator('.version-picker-selection')).toHaveAttribute('data-selected',chosenId);
      await expect(root.locator('.version-picker-selection')).not.toContainText('.jsonl');
      await click("취소", root);
    }
    await go("experiments");
    await page.locator("#exp-new").click();
    const root = dialog("새 실험");
    for (const [stage, alias] of [["parse", "pdf"], ["chunking", "chunking"], ["embed", "embedding"]]) {
      await root.locator("#exp-new-stage").selectOption(stage);
      await root.locator("#exp-new-value-search").fill(`E2E ${alias} alias`);
      const option = root.getByRole("option", { name: `E2E ${alias} alias (저장 버전의 설정)`, exact: true });
      await expect(option).toBeVisible();
      await option.click();
    }
    // 기존 데이터: 저장한 검색용 변환 결과를 별칭으로 찾아 고른다
    await root.locator("#exp-wizard-next").click();
    await root.locator("#exp-wizard-next").click();
    await expandAdvanced(root);
    await root.getByLabel("이미 준비한 조각으로 시작하기").check();
    await root.getByRole("searchbox", { name: "A에서 쓸 준비한 문서 조각 버전 검색" }).fill("E2E embedding alias");
    await expect(root.locator(".version-picker-options").getByRole("checkbox")).toHaveCount(1);
    await click("취소", root);
  });
}


async function extendedScenarios() {
  await step(
    "experiments: resume a comparison interrupted before background execution",
    async () => {
      const saved = await api("post", "/stage-settings", {
        stage: "embed",
        name: "E2E OpenAI fixture",
        config: { op: "openai", params: { model: "text-embedding-3-small" } },
      });
      const chunks = await api("post", "/stage-settings", {
        stage: "chunking",
        name: "E2E alternate fixture",
        config: {
          levels: [
            {
              name: "chunk",
              steps: [{ op: "recursive", params: { size: 80, overlap: 10 } }],
            },
          ],
        },
      });
      const created = await json(
        await page.request.post("/test-only/paused-comparison", {
          data: {
            name: "E2E resume",
            questions: ["용지 걸림"],
            a: { embed: saved.setting_id },
            b: { chunking: chunks.setting_id },
          },
        }),
      );
      const [a, b] = created.experiments;
      await go(`experiments?exp=${a}&cmp=${b}`);
      await page.reload();
      await page.evaluate(() =>
        sessionStorage.setItem("rag-openai-api-key", "sk-e2e-test-key"),
      );
      await page.reload();
      await page.locator("#exp-continue-comparison").click();
      await poll(
        () => api("get", "/experiments/" + a),
        (x) => x.experiment.status === "done",
      );
      await poll(
        () => api("get", "/experiments/" + b),
        (x) => x.experiment.status === "done",
      );
      await page.locator("#exp-refresh").click();
      await expect(button("답변 나란히 보기").first()).toBeEnabled();
    },
  );
  await step(
    "pagination: 105 real question results, experiments, traces and artifacts",
    async () => {
      const exp = await api("post", "/experiments", {
        name: "E2E pagination",
        owner: "E2E",
        dataset: "pagination",
        config,
        enqueue: true,
      });
      await poll(
        () => api("get", "/experiments/" + exp.experiment_id),
        (x) => x.experiment.status === "done",
        120000,
      );
      await go("experiments?exp=" + exp.experiment_id);
      await button("더 보기 (5개 남음)").click();
      await expect(page.locator("#exp-results-tbody tr")).toHaveCount(105);
      for (let i = 0; i < 50; i++)
        await api("post", "/experiments", {
          name: `E2E list ${i}`,
          owner: "E2E",
          dataset: "smoke",
          config,
          enqueue: false,
        });
      await page.locator("#exp-refresh").click();
      await page.locator("#exp-dataset-filter").selectOption("");
      await page.locator('[aria-label="실험 목록"]').first()
        .getByRole("button", { name: /^더 보기 \(\d+개 남음\)$/ }).click();
      await expect(page.locator(".list-count").first()).toContainText(
        "개 실험",
      );
    },
  );
  await step("shared index: saved embeddings and work result entry points", async () => {
    async function saved(stage, body) {
      const job = await api("post", "/data/versions/" + stage, body);
      return (await poll(() => api("get", "/data/versions/jobs/" + job.job_id), (j) => j.status === "done")).result;
    }
    const parsed = await saved("pdf", { filename: "sample_manual.pdf", parse: { op: "pymupdf", params: { extract_images: false } } });
    const chunked = await saved("chunking", { source: parsed, chunking: config.chunking });
    const embedded = await saved("embedding", { source: chunked, embed: { op: "hash", params: { dim: 16 } } });
    await go("embedding");
    await click("공유 인덱스 만들기");
    const root = dialog("공유 인덱스 만들기");
    await expect(root).toContainText("모든 사용자가 조회하고 검색할 수 있어요");
    await expect(root.getByRole("button", { name: "공유 인덱스 생성", exact: true })).toBeDisabled();
    await root.locator('[name="shared-index-source"]').first().check();
    await root.getByLabel("별칭", { exact: true }).fill("E2E shared index alias");
    const response = page.waitForResponse((r) => new URL(r.url()).pathname === "/api/indexes/from-results" && r.request().method() === "POST");
    await click("공유 인덱스 생성", root);
    const job = await json(await response);
    const completed = await poll(() => api("get", "/jobs/" + job.job_id), (j) => j.status === "done");
    await expect(root).toHaveCount(0);
    // 화면은 작업 감시기가 다음에 확인할 때(진행 중이면 5초마다) 목록을 다시 불러오므로 그만큼 기다린다
    const sharedRow = page.locator("#view-embedding .version-card").filter({hasText:"E2E shared index alias"}).first();
    await expect(sharedRow).toBeVisible({ timeout: 15000 });
    await openVersionDetails(sharedRow);
    await expect(page.locator("#view-embedding .version-alias").filter({ hasText: "E2E shared index alias" })).toBeVisible();
    assert.ok((await api("get", "/indexes")).some((row) => row.index_version === completed.result.index_version));
    const work = await api("post", "/rag-work", { source_files: ["sample_manual.pdf"] });
    await api("post", `/rag-work/${work.work_id}/steps/embed`, { revision: work.revision, config: {}, sources: [embedded] });
    await go(`rag-work?work=${work.work_id}&stage=embed`);
    await page.locator("#work-result-pane").getByRole("button", { name: "공유 인덱스 만들기", exact: true }).click();
    await expect(dialog("공유 인덱스 만들기").getByRole("button", { name: "공유 인덱스 생성", exact: true })).toBeEnabled();
    await expect(dialog("공유 인덱스 만들기").getByRole("list", { name: "선택한 임베딩" })).toContainText("현재 작업의 임베딩");
    await click("취소", dialog("공유 인덱스 만들기"));
  });
  await step(
    "index builder: cache controls, index add/remove, presets and queue",
    async () => {
      await go("retrieval");
      await click("공유 인덱스 만들기");
      let root = dialog("원본 PDF로 공유 인덱스 만들기");
      await click("취소", root);
      await click("공유 인덱스 만들기");
      root = dialog("원본 PDF로 공유 인덱스 만들기");
      const preset = root.getByRole("combobox", { name: "구조 프리셋" });
      await preset.selectOption({ index: 1 });
      for (const flow of await root.locator(".pe-flow-btn").all())
        await flow.click();
      await click("＋ 인덱스 추가", root);
      await button("인덱스 빼기", root).last().click();
      const embeds = root.getByRole("combobox", {
        name: "임베딩 연산자",
        exact: true,
      });
      for (const select of await embeds.all())
        await select.selectOption("hash");
      for (const id of ["enabled", "pdf_parsing", "embedding", "index"]) {
        const el = root.locator("#build-cache-" + id);
        if ((await el.getAttribute("type")) === "checkbox") {
          await el.uncheck();
          await el.check();
        } else {
          await el.selectOption("bypass");
          await el.selectOption("read_write");
        }
      }
      const queued = page.waitForResponse(
        (r) =>
          r.url().endsWith("/api/indexes") && r.request().method() === "POST",
      );
      await click("대기열에 추가", root);
      const job = await json(await queued);
      await poll(
        () => api("get", "/jobs/" + job.job_id),
        (j) => j.status === "done",
      );
    },
  );
  await step(
    "catalog pagination, source pagination and rerun/existing result actions",
    async () => {
      const parse = { op: "pymupdf", params: { extract_images: false } };
      for (let i = 0; i < 13; i++) {
        const job = await api("post", "/data/versions/pdf", {
          filename: "sample_manual.pdf",
          parse,
        });
        await poll(
          () => api("get", "/data/versions/jobs/" + job.job_id),
          (j) => j.status === "done",
        );
      }
      await go("pdf");
      await page.reload();
      const grouped=await api('get','/data/versions/pdf?grouped=true&limit=100');
      assert.ok(grouped.record_total>grouped.total,'repeated documents must be grouped');
      await expect(page.locator('#view-pdf .version-group')).toHaveCount(Math.min(8,grouped.total));
      const groupDetail=await openVersionDetails(page.locator('#view-pdf .version-card[data-members]').first());
      const member=groupDetail.locator('.version-members .version-card').nth(1);
      await expect(member).toBeVisible();
      await (await openVersionDetails(member))
        .locator(".card-open-result")
        .click();
      await click("닫기", dialog("문서 읽기 결과"));
      await click("고급: 이 단계만 따로 만들기", page.locator("#main-content > div:not([hidden]) .page-head"));
      await dialog("문서 읽기")
        .locator(".version-metadata button")
        .first()
        .click();
      await click("닫기", dialog("문서 읽기 결과"));
      await go("chunking");
      await click("고급: 이 단계만 따로 만들기", page.locator("#main-content > div:not([hidden]) .page-head"));
      let root = dialog("조각 나누기");
      await openSourcePicker(root);
      const sourcePager = root.getByRole("navigation", {
        name: "파싱 버전 선택 페이지",
      });
      await click("다음", sourcePager);
      await click("이전", sourcePager);
      await click("취소", root);
      // 2쪽(13번째 벡터부터)이 있는 작업 임베딩을 고른다. 가장 최근 것은 앞 단계가 만든 5개짜리일 수 있고,
      // 목록의 vector_count 는 인덱스 여러 개의 합이라 결과 화면 한 행렬의 개수(total)로 확인한다.
      let paged = null;
      for (const record of (await api("get", "/data/versions/embedding?status=done&limit=100")).records) {
        if (record.kind !== "work") continue;
        const shown = await api("get", `/data/versions/embedding/result?kind=work&record_id=${record.record_id}&limit=12`);
        if (shown.total > 12) { paged = record; break; }
      }
      assert.ok(paged, "a work embedding with a second page");
      await go(`embedding?kind=work&version=${paged.record_id}`);
      root = dialog("검색용 변환 결과");
      await click("다음", root);
      await expect(root).toContainText("13–");
      await click("이전", root);
      await click("닫기", root);
    },
  );
  await step(
    "versions: failed embedding retry and existing version link",
    async () => {
      const job = await api("post", "/data/versions/embedding", {
        source: { kind: "version", record_id: "missing-e2e" },
        embed: { op: "hash", params: { dim: 64 } },
      });
      await expect
        .poll(
          async () =>
            (await api("get", "/data/versions/jobs/" + job.job_id)).status,
          { timeout: 15000 },
        )
        .toBe("failed");
      await go("embedding");
      await page.reload();
      const row = page.locator(`.version-card[data-record="${job.job_id}"]`);
      await click("설정 확인하고 다시 실행", await openVersionDetails(row));
      const root = dialog("검색용 변환·색인");
      await openSourcePicker(root);
      await root.locator('[name="embedding-chunk-source"]').first().check();
      await startData("embedding", "검색용 변환·색인 다시 실행", root);
      await click("고급: 이 단계만 따로 만들기", page.locator("#main-content > div:not([hidden]) .page-head"));
      const create = dialog("검색용 변환·색인");
      await openSourcePicker(create);
      await create.locator('[name="embedding-chunk-source"]').first().check();
      await create
        .getByRole("combobox", { name: "임베딩 공급자", exact: true })
        .selectOption("hash");
      await expandAdvanced(create);
      await create.getByRole("spinbutton", { name: /^차원/ }).fill("64");
      await create.locator(".version-metadata button").first().click();
      await expect(dialog("검색용 변환 결과")).toBeVisible();
      await click("닫기", dialog("검색용 변환 결과"));
    },
  );
  await step(
    "settings: cache stage/all clear and toast close",
    async () => {
      await go("home");
      const job = await api("post", "/indexes", { config, user: "e2e" });
      await poll(() => api("get", "/jobs/" + job.job_id), (j) => j.status === "done");
      await go("settings");
      const cache = page.getByRole("region", { name: "캐시", exact: true });
      await cache.getByRole("button", { name: /캐시 비우기/ }).first().click();
      await click("취소", dialog("캐시 비우기"));
      await cache.getByRole("button", { name: /캐시 비우기/ }).first().click();
      await click("비우기", dialog("캐시 비우기"));
      await click("모두 비우기", cache);
      await click("비우기", dialog("캐시 비우기"));
      await expect(cache).toContainText("쌓인 캐시가 없어요.");
      await click("알림 닫기");
    },
  );
  await step("settings: nickname change survives reload", async () => {
    await go("settings");
    await page.getByRole("textbox", { name: "닉네임", exact: true }).fill("다정한 테스트 수달");
    await click("닉네임 바꾸기");
    await expect(page.locator("#view-settings")).toContainText("닉네임을 바꿨어요.");
    await page.reload();
    await expect(page.getByRole("textbox", { name: "닉네임", exact: true })).toHaveValue("다정한 테스트 수달");
    await expect(page.locator(".top-account")).toContainText("다정한 테스트 수달");
  });

}

async function recoveryScenarios() {
  await step(
    "recovery: work result retry and PDF first-page recovery",
    async () => {
      await go(`rag-work?work=${workId}&stage=parse`);
      assert.ok(workId,'completed work fixture is required for recovery');
      const fault=`**/api/rag-work/${workId}/steps/parse?*`;
      await page.route(fault,route=>route.fulfill({status:503,json:{detail:'E2E transient'}}),{times:1});
      try {
        await page.reload();
        await click('다시 불러오기');
        await expect(page.locator('#work-pdf-navigation')).toBeVisible();
      } finally {await page.unroute(fault);}
      await page.route(
        "**/api/labs/history/pdf/result?*",
        async (route) =>
          route.fulfill({ status: 404, json: { detail: "E2E missing page" } }),
        { times: 1 },
      );
      await go(`pdf?kind=version&version=${pdfVersion}&page=2`);
      await click("첫 쪽 보기", dialog("문서 읽기 결과"));
      await expect(dialog("문서 읽기 결과").locator('[name="page"]')).toHaveValue(
        "1",
      );
      await click("닫기", dialog("문서 읽기 결과"));
    },
  );
  await step(
    "recovery buttons: experiment note and note comparison load retry",
    async () => {
      const other = (await api("get", "/experiments")).find(
        (e) => e.experiment_id !== experimentId,
      ).experiment_id;
      await go(`experiments?exp=${experimentId}&cmp=${other}`);
      // Finish the initial loads before installing one-shot failures for the reload.
      await expect(page.locator("#exp-note-edit")).toBeVisible();
      await expect(page.locator("#exp-note-compare table").first()).toBeVisible();
      await page.route(
        `**/api/experiments/${experimentId}/note`,
        (route) =>
          route.fulfill({ status: 503, json: { detail: "E2E transient" } }),
        { times: 1 },
      );
      await page.reload();
      await click("다시 시도", page.locator("#exp-note"));
      await expect(page.locator("#exp-note-edit")).toBeVisible();
      await page.route(
        `**/api/experiments/${experimentId}/compare/${other}`,
        (route) =>
          route.fulfill({ status: 503, json: { detail: "E2E transient" } }),
        { times: 1 },
      );
      await page.reload();
      await click("다시 시도", page.locator("#exp-note-compare"));
      await expect(
        page.locator("#exp-note-compare table").first(),
      ).toBeVisible();
    },
  );
}
async function tracesScenarios() {
  await step("traces: default all, work records, selected list item and refresh paging", async () => {
    const workTraces = (await api("get", "/learning/trace-list?source=work&category=questions&limit=100")).records;
    assert.ok(workTraces.length > 0,'completed work answers belong to the question tab');
    const workStages=(await api('get','/learning/trace-list?source=work&category=work&limit=100')).records;
    assert.ok(workStages.length>0,'offline work steps belong to the work tab');
    await go(`traces?trace=${workTraces[0].trace_id}`);
    await expect(page.locator("#trace-source")).toHaveValue("all");
    await expect(page.locator('.file-list[aria-label="실행 기록 목록"] button[aria-current="true"]')).toHaveCount(1);
    await page.locator("#trace-source").selectOption("work");
    await expect(page.locator('.file-list[aria-label="실행 기록 목록"] > li')).toHaveCount(Math.min(50, workTraces.length));
    await page.goto('/traces?tab=work');
    await page.waitForURL(/\/jobs/);
    await expect(page.locator('#view-jobs h1')).toHaveText('작업 큐');
    await go('traces');
    await page.locator("#trace-source").selectOption("all");
    await page.locator("#trace-more").click();
    await expect(page.locator('.file-list[aria-label="실행 기록 목록"] > li')).toHaveCount(100);
    await page.locator("#traces-refresh").click();
    await expect(page.locator('.file-list[aria-label="실행 기록 목록"] > li')).toHaveCount(50);
  });
  await step(
    "traces: filters, graph, timing, tabs and run comparison",
    async () => {
      const longConfig = structuredClone(config);
      longConfig.post = Array.from({ length: 20 }, () => ({
        op: "limit",
        params: { top_k: 5 },
      }));
      const fixture = await api("post", "/experiments", {
        name: "E2E long trace",
        owner: "E2E",
        dataset: "smoke",
        config: longConfig,
        generate: true,
        enqueue: true,
      });
      await poll(
        () => api("get", "/experiments/" + fixture.experiment_id),
        (x) => x.experiment.status === "done",
      );
      await go("traces?source=all");
      await page.locator("#traces-refresh").click();
      await page.locator("#trace-source").selectOption("all");
      await page.locator("#trace-search").fill("용지");
      await page.locator("#trace-search").press("Enter");
      await expect(page).toHaveURL(/[?&]q=%EC%9A%A9%EC%A7%80/);
      await page.locator("#trace-search").fill("");
      await page.locator("#trace-search").press("Enter");
      for(const [name,key] of [['정답 놓침','wrong'],['쪽수 안 맞음','invalid'],['멈춤','err']]) {
        const chip=page.locator('#trace-filter').getByRole('checkbox',{name,exact:true});
        if(key==='err')await expect(chip).toHaveAttribute('id','trace-errors');
        await chip.check();await expect(chip).toBeChecked();
        await expect.poll(()=>new URL(page.url()).searchParams.get(key)).toBe('1');
        await chip.uncheck();await expect(chip).not.toBeChecked();
        await expect.poll(()=>new URL(page.url()).searchParams.has(key)).toBe(false);
      }
      await page.locator("#trace-detail").waitFor();
      await page.locator("#trace-more").click();
      const longTrace = (await api("get", "/traces?source=all&limit=200")).find(
        (t) => t.stages > 15,
      );
      assert.ok(
        longTrace,
        "fixture must include a trace longer than the collapsed view",
      );
      await go(`traces?source=all&trace=${longTrace.trace_id}`);
      await page
        .locator('.file-list[aria-label="실행 기록 목록"] button')
        .first()
        .click();
      await go(`traces?source=all&trace=${longTrace.trace_id}`);
      // 시간과 설정은 접지 않고 바로 보인다.
      await expect(page.locator("#trace-detail summary").filter({hasText:/시간 자세히|이 답을 만든/})).toHaveCount(0);
      await expect(page.locator(".trace-made-with .trace-setting-chips li").first()).toBeVisible();
      await expect(page.locator("#trace-graph .trace-prep")).toContainText("준비된 데이터");
      await expect(page.locator(".trace-route")).toBeVisible();
      await verifyGraph(page);
      await page.setViewportSize({ width: 390, height: 844 });
      await verifyGraph(page);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 2));
      await page.screenshot({ path: path.join(out, "trace-mobile.png"), fullPage: true });
      await page.setViewportSize({ width: 1440, height: 1000 });
      await page.screenshot({ path: path.join(out, "trace-desktop.png"), fullPage: true });
      const nodes = page.locator('.trace-graph .trace-node');
      for (let i = 0; i < (await nodes.count()); i++)
        if (await nodes.nth(i).isEnabled()) await nodes.nth(i).click();
      await expect(page.locator("#stage-raw")).toContainText("입력 복사");
      await page.getByRole("tab", { name: "두 실행 비교", exact: true }).click();
      await page.locator("#cmp-source").selectOption("all");
      await page.locator("#cmp-run-btn").click();
      await page.locator("#cmp-table").waitFor();
      await page.locator("#cmp-swap-btn").click();
      await page.locator("#cmp-run-btn").click();
      await page.locator("#cmp-a-input").click();
      const more = page
        .getByRole("listbox", { name: "실행 A 후보" })
        .getByRole("option")
        .filter({ hasText: "더 보기" });
      await more.click();
      await page.locator("#cmp-a-input").fill("용지");
      await page
        .getByRole("listbox", { name: "실행 A 후보" })
        .getByRole("option")
        .first()
        .click();
      await page.locator("#cmp-run-btn").click();
      await page.getByRole("tab", { name: "질문 실행", exact: true }).click();
    },
  );
}
async function artifactsScenarios() {
  await step(
    "artifacts: all categories, search, row jump and download",
    async () => {
      await go("artifacts");
      for (const category of [
        "runs",
        "experiments",
        "traces",
        "indexes",
        "parsed",
      ]) {
        await page.locator("#category").selectOption(category);
        await page.locator("#artifact-search").fill("");
        await click("찾기", page.locator("#view-artifacts"));
        await page.locator("#artifact-detail").waitFor();
        await expect(page.locator('#artifact-path')).toContainText(category+'/');
        await page
          .locator('.file-list[aria-label="산출물"] button')
          .first()
          .click();
        if (category === "runs") {
          const pager = page.locator("#view-artifacts .list-pane .pagination");
          await click("다음", pager);
          await expect(pager).toContainText("2 페이지");
          await click("이전", pager);
        }
        if (
          await page.locator('#artifact-detail input[type="number"]').count()
        ) {
          await page.locator('#artifact-detail input[type="number"]').fill("1");
          await click("이동", page.locator("#artifact-detail"));
        }
        const download = page.waitForEvent("download");
        await page.locator("#download-artifact").click();
        const file = await download;
        assert.equal(await file.failure(), null);
        await file.saveAs(
          path.join(
            out,
            "download-" + category + "-" + file.suggestedFilename(),
          ),
        );
      }
    },
  );
  await step(
    "previews: nested vector/PDF/artifact dialogs, row jump and downloads",
    async () => {
      const index = (await api("get", "/indexes")).find(
        (i) => i.status === "ready",
      );
      assert.ok(index);
      await go(`artifacts?path=indexes/${index.index_version}/chunks.jsonl`);
      await page
        .getByRole("link", { name: /^벡터 \d+행 보기$/ })
        .first()
        .click();
      await expect(
        page.getByRole("dialog", { name: /^벡터 \d+행$/ }),
      ).toContainText("색인에 사용한 청크");
      await page.locator("dialog[open] .prov-link").first().click();
      await click("PDF 분석 열기", page.locator("#pg-citation-preview"));
      await expect(dialog("원본 PDF")).toBeVisible();
      await click("닫기", dialog("원본 PDF"));
      await go(`artifacts?path=indexes/${index.index_version}/vectors.npy`);
      await page.getByRole("link", { name: "청크 보기", exact: true }).click();
      await click("닫기", page.locator("dialog[open]"));
      await go(`rag-work?work=${workId}&stage=parse`);
      await page
        .getByRole("link", { name: "PDF 추출물 보기", exact: true })
        .click();
      const root = page.locator("#artifact-preview");
      await root.locator('input[type="number"]').fill("2");
      await click("이동", root);
      await Promise.all([
        page
          .waitForEvent("download")
          .then(async (file) => assert.equal(await file.failure(), null)),
        click("다운로드", root),
      ]);
      await click("닫기", root);
    },
  );
}
async function submissionScenarios() {
  await step(
    "submission: runner issue, copy, rotate, disable; grading key",
    async () => {
      await go("submission");
      await click("상태 새로고침");
      await click("토큰 발급");
      await click("Runner Bearer 토큰 복사");
      assert.ok(
        (await page.evaluate(() => navigator.clipboard.readText())).length > 20,
      );
      await page.getByRole("button",{name:/^1\. 인증 토큰 준비/}).click();
      await click("토큰 재발급");
      await click("취소", dialog("Runner 토큰 재발급"));
      await click("토큰 재발급");
      await click("재발급", dialog("Runner 토큰 재발급"));
      await click("인증 해제");
      await click("인증 해제", dialog("Runner 인증 해제"));
      await page.getByRole("button",{name:/^2\. 제출할 작업 잠그기/}).click();
      const keys = page.getByRole("region", { name: "채점용 OpenAI 키" });
      await keys.locator('[name="key"]').fill("sk-e2e-grading-key");
      await click("키 저장", keys);
      await expect(keys).toContainText("키 저장됨");
      await page.locator("#submission-work").selectOption(workId);
      // 공식 기준과 다른 모델·임베딩은 경고일 뿐 제출을 막지 않는다 (d87a049). 잠금은 다음 단계에서 확인한다.
      await expect(page.getByRole("region", { name: "제출 호환성 경고" })).toContainText("제출을 막지 않아요");
      await expect(
        button("제출", page.locator("#view-submission")),
      ).toBeEnabled();
    },
  );
  await step(
    "submission warnings: four document private index without rebuilding, confirm and finish",
    async () => {
      for (const name of ["QSG-INKJET-CVT830.pdf", "QSG-LASER-CVL2480.pdf"])
        fs.copyFileSync(path.join(out, "data/pdfs/sample_manual.pdf"), path.join(out, "data/pdfs", name));
      const files = ["sample_manual.pdf", "second_manual.pdf", "QSG-INKJET-CVT830.pdf", "QSG-LASER-CVL2480.pdf"];
      const submissionWork = await api("post", "/rag-work", { source_files: files });
      for (const [stage, cfg] of [["parse", { op: "pymupdf", params: { extract_images: false } }],
        ["chunking", config.chunking], ["embed", { op: "hash", params: { dim: 16 } }]]) {
        const w = await api("get", "/rag-work/" + submissionWork.work_id);
        await api("post", `/rag-work/${w.work_id}/steps/${stage}`, { revision: w.revision, config: cfg });
      }
      await api("put", "/submissions/grading-key", { key: "sk-e2e-grading-key" });
      const indexCount = (await api("get", "/indexes")).length;
      let buildRequests = 0;
      const trackBuild = (request) => {
        if (new URL(request.url()).pathname === "/api/submissions/index" && request.method() === "POST") buildRequests++;
      };
      page.on("request", trackBuild);
      await go("submission");
      await click("상태 새로고침");
      await page.getByRole("button",{name:/^2\. 제출할 작업 잠그기/}).click();
      await page.locator("#submission-work").selectOption(submissionWork.work_id);
      await expect(button("후보 인덱스 빌드")).toHaveCount(0);
      await expect(page.getByRole("region", { name: "제출 호환성 경고" })).toContainText("제출을 막지 않아요");
      await expect(page.getByRole("region", { name: "제출 호환성 경고" })).toContainText("QSG-INKJET-CVT830.pdf");
      await expect(page.getByRole("group", { name: "제출에 사용할 색인" })).toContainText("문서 4개");
      await expect(page.getByRole("group", { name: "제출에 사용할 색인" })).toContainText("현재 작업 색인");
      const ready = await api("get", "/submissions/candidates/" + submissionWork.work_id);
      const chosenIndex = ready.indexes[0].index_version;
      assert.equal(ready.indexes[0].scope, "work");
      await expect(
        button("제출", page.locator("#view-submission")),
      ).toBeEnabled();
      await click("제출", page.locator("#view-submission"));
      await click("취소", dialog("제출 잠금 확인"));
      await click("제출", page.locator("#view-submission"));
      await click("제출 확정", dialog("제출 잠금 확인"));
      await expect(page.locator("#view-submission")).toContainText(
        "제출 잠금 중",
      );
      assert.equal((await api("get", "/submissions")).active.index_version, chosenIndex);
      assert.equal((await api("get", "/indexes")).length, indexCount);
      assert.equal(buildRequests, 0);
      page.off("request", trackBuild);
      await page.getByRole("button",{name:/^1\. 인증 토큰 준비/}).click();
      await expect(button("토큰 발급")).toBeDisabled();
      await expect(page.locator("#view-submission")).toContainText("평가 중에는 바꿀 수 없어요");
      await page.getByRole("button",{name:/^3\. 값 복사해서/}).click();
      for (const label of ["Base URL", "커밋 SHA", "메모"]) {
        await click(label + " 복사");
        assert.ok(await page.evaluate(() => navigator.clipboard.readText()));
      }
      await page.getByRole("button",{name:/^4\. 평가 종료/}).click();
      await click("평가 종료");
      await click("취소", dialog("평가 종료"));
      await click("평가 종료");
      await click("평가 종료 확인", dialog("평가 종료"));
      await page.getByRole("button",{name:/^2\. 제출할 작업 잠그기/}).click();
      await expect(page.locator("#submission-work")).toBeVisible();
    },
  );
}
async function googleScenarios() {
  await step(
    "Google session: encrypted personal key save/change/delete and logout",
    async () => {
      await go("settings");
      await expect(page.locator("#google-logout")).toBeVisible();
      await page.locator("#openai-key").fill("sk-e2e-account-key");
      await click("저장");
      await expect(page.locator("#view-settings")).toContainText(
        "계정에 저장했어요.",
      );
      await page.reload();
      await expect(button("지우기")).toBeVisible();
      await page.locator("#openai-key").fill("sk-e2e-changed-key");
      await click("키 변경");
      await click("지우기");
      await expect(page.locator("#view-settings")).toContainText(
        "저장된 작업용 OpenAI 키를 지웠어요.",
      );
      await page.evaluate(() =>
        sessionStorage.setItem("rag-openai-api-key", "sk-e2e-tab-key"),
      );
      await page.reload();
      await click("이 탭의 키 저장");
      await expect(page.locator("#view-settings")).toContainText(
        "계정에 저장했어요.",
      );
      assert.equal(
        await page.evaluate(() => sessionStorage.getItem("rag-openai-api-key")),
        null,
      );
      await Promise.all([page.waitForNavigation({ waitUntil: "networkidle" }), page.locator("#google-logout").click()]);
      await expect(page.locator("#google-login")).toBeVisible();
    },
  );
  await step(
    "Google session: two-owner shared work, private writes and unauthenticated guard",
    async () => {
      await page.goto("/test-only/login/alice@example.test");
      await api("put", "/team-members/me", {display_name: "Google 작성자 가"});
      const created = await api("post", "/rag-work", {
        source_files: ["sample_manual.pdf"], name: "Alice shared result",
      });
      const catalog = await api("get", "/rag-work/catalog");
      const parse = catalog.workflow.find(item => item.key === "parse").config;
      const work = (await api("post", `/rag-work/${created.work_id}/steps/parse`, {revision: 0, config: parse})).work;
      await page.goto("/test-only/login/bob@example.test");
      await sharedWorkScenario(work, "Google 작성자 가");
      const denied = await page.request.put(`/api/rag-work/${work.work_id}/steps/parse/config`, {
        data: {revision: work.revision, config: parse}, headers: {Origin: baseURL},
      });
      assert.equal(denied.status(), 404);
      await go("settings");
      await Promise.all([page.waitForNavigation({ waitUntil: "networkidle" }), page.locator("#google-logout").click()]);
      const unauth = await page.request.get("/api/rag-work");
      assert.equal(unauth.status(), 401);
    },
  );
}


async function sharedWorkScenario(work, author) {
  await page.goto("/rag-work");
  await page.locator("#work-search").fill(author);
  const link = page.locator(`#work-list a[href*="${work.work_id}"]`);
  await expect(link).toBeVisible();
  await expect(link).toContainText(author);
  await link.click();
  await go(`rag-work?work=${work.work_id}&stage=parse`);
  await expect(page.locator("#work-shared")).toContainText(`${author}님의 작업이에요`);
  await expect(page.locator("#work-reuse")).toBeVisible();
  await expect(page.locator("#work-stage-form")).toHaveCount(0);
  await expect(page.locator("#work-run-defaults")).toHaveCount(0);
  await expect(page.locator("#work-job-cancel")).toHaveCount(0);
  await expect(page.getByRole("button", {name: "MCP 연결", exact: true})).toHaveCount(0);
  const result = await api("get", `/rag-work/${work.work_id}/steps/parse?preview=true`);
  assert.ok(result.result.rows.length);
  await expect(page.locator("#work-result")).not.toBeEmpty();
  assert.ok((await api("get", `/traces/${result.result.trace_id}`)).length);
  await page.locator("#work-reuse").click();
  await page.waitForURL(url => url.searchParams.has("work") && url.searchParams.get("work") !== work.work_id);
  await expect(page.locator("#work-stage-form")).toBeVisible();
  await expect(page.locator("#work-run-defaults")).toBeVisible();
  const copied = await api("get", `/rag-work/${new URL(page.url()).searchParams.get("work")}`);
  assert.equal(copied.can_edit, true);
  assert.equal(copied.comparison, null);
  assert.equal((await api("get", `/rag-work/${work.work_id}`)).revision, work.revision);
}
