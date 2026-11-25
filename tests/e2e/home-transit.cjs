const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { expect } = require("playwright/test");

exports.homeScenarios = async ({ step, page, go, api, poll }) => {
  await step("home: transit routes, separated arrivals, question, failures and responsive screenshots", async () => {
    await go("home");
    await expect(page.getByRole("heading", { name: "질문이 답이 되기까지" })).toBeVisible();
    const initial = await api("get", "/overview");
    if (!initial.route) await expect(page.getByRole("button", { name: "질문하기", exact: true })).toBeDisabled();
    if (!initial.experiments) await expect(page.getByRole("heading", { name: "비교 노선은 개통 전이에요" })).toBeVisible();
    const response = await page.request.post("/test-only/transit-fixture");
    assert.ok(response.ok(), await response.text());
    const fixture = await response.json();
    try {
      await page.reload();
      const home = page.locator("#view-home");
      await expect(home).toContainText("Luna 교정 데이터 v2");
      await expect(home.getByRole("heading", { name: "비교 노선이 열렸어요" })).toBeVisible();
      await expect(home.getByRole("link", { name: /검색용 변환·색인, 문서 임베딩·색인, 오늘 멈춘 작업/ })).toBeVisible();
      await expect(home.getByRole("button", { name: "키 넣기", exact: true })).toHaveCount(0);
      await expect(home.locator(".operation-board").getByRole("link", { name: "키 넣기", exact: true })).toBeVisible();
      assert.equal(await home.locator(".operation-board").evaluate(el => getComputedStyle(el).backgroundColor), "rgb(27, 42, 74)");
      const old = home.getByRole("button", { name: /어제 멈춘 작업/ });
      await expect(old).toHaveAttribute("aria-expanded", "false");
      await old.click();
      await expect(home.locator("#old-failures-list")).toBeVisible();
      await old.click();
      await expect(home.locator("#old-failures-list")).toBeHidden();
      await home.locator(".operation-board").getByRole("button", { name: "다시 실행", exact: true }).click();
      await poll(() => api("get", `/rag-work/${fixture.retry_work_id}`), work => work.job?.status === "done");
      const before = await api("get", "/overview");
      await home.getByRole("button", { name: /^공식 제출 \d/ }).click();
      await expect(home.locator(".arrival-list")).toContainText("공식 제출 배치");
      assert.equal(before.arrival_counts.manual, initial.arrival_counts.manual);
      assert.equal(before.arrival_counts.submission, initial.arrival_counts.submission + 2);
      await home.getByRole("button", { name: /^직접 물어본 것/ }).click();
      if (!before.arrival_counts.manual) {
        await expect(home).toContainText("아직 직접 출발한 질문이 없어요");
        await home.getByRole("button", { name: "공식 제출 답변 보기" }).click();
        await expect(home.locator(".arrival-list")).toContainText("공식 제출 배치");
      }
      await home.getByLabel("매뉴얼에 물어볼 내용").fill("용지 걸림 해결 방법을 알려 주세요");
      await home.getByRole("button", { name: "질문하기", exact: true }).click();
      await expect(home.locator(".arrival-row").first()).toContainText("용지 걸림 해결 방법을 알려 주세요");
      await expect(home.getByRole("button", { name: /^직접 물어본 것/ })).toHaveAttribute("aria-pressed", "true");
      assert.equal((await api("get", "/overview")).arrival_counts.manual, before.arrival_counts.manual + 1);
      const trace = await home.locator(".arrival-row").first().getAttribute("href");
      await home.locator(".arrival-row").first().click();
      await expect(page).toHaveURL(new RegExp(trace.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "$"));
      await go("home");
      const station = home.getByRole("link", { name: /^문서 읽기, 파싱/ });
      await station.focus();
      await expect(station).toBeFocused();
      await page.keyboard.press("Enter");
      await expect(page).toHaveURL(/\/pdf$/);
      await go("home");
      assert.ok(!/@/.test(await home.innerText()), "raw email is visible");
      assert.ok(!/@/.test(await page.locator(".top-account").innerText()), "raw email is visible in avatar");
      const output = path.resolve(".uitest/home-transit");
      fs.mkdirSync(output, { recursive: true });
      await page.setViewportSize({ width: 1440, height: 1700 });
      await expect(home.locator(".horizontal-map")).toBeVisible();
      await page.screenshot({ path: path.join(output, "home-1440.png"), fullPage: true, animations: "disabled" });
      await page.setViewportSize({ width: 390, height: 844 });
      await expect(home.locator(".horizontal-map")).toBeHidden();
      await expect(home.locator(".vertical-map")).toBeVisible();
      assert.equal(await home.locator("h1").evaluate(el => getComputedStyle(el).fontSize), "34px");
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "mobile page overflows");
      await page.screenshot({ path: path.join(output, "home-390.png"), fullPage: true, animations: "disabled" });
      await page.emulateMedia({ reducedMotion: "reduce" });
      assert.equal(await home.locator(".transit-train").evaluate(el => getComputedStyle(el).animationName), "none");
      await page.emulateMedia({ reducedMotion: "no-preference" });
      await page.evaluate(() => document.documentElement.dataset.theme = "dark");
      const palette = await home.evaluate(el => { const s = getComputedStyle(el); return [s.getPropertyValue("--line-prep").trim(), s.getPropertyValue("--line-question").trim(), s.getPropertyValue("--line-compare").trim(), s.getPropertyValue("--surface").trim()]; });
      assert.deepEqual(palette, ["#2F6FD6", "#0A7F5A", "#E2711D", "#18243A"]);
      await page.screenshot({ path: path.join(output, "home-390-dark.png"), fullPage: true, animations: "disabled" });
      await page.evaluate(() => document.documentElement.dataset.theme = "light");
    } finally {
      await api("post", `/submissions/${fixture.submission_id}/finish`, { portal_evaluation_completed: true });
      await page.setViewportSize({ width: 1440, height: 1000 });
    }
  });
};
