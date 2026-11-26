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
      await expect(home.locator("#home-route")).toContainText("팀 기본 설정으로 찾아요");
      await expect(home.locator("#home-route [data-tip]")).toHaveAttribute("data-tip",/Luna 교정 데이터 v2/);
      await expect(home.getByRole("heading", { name: "비교 노선이 열렸어요" })).toBeVisible();
      await expect(home.getByRole("link", { name: /검색용 변환·색인, 문서 임베딩·색인, 오늘 멈춘 작업/ })).toBeVisible();
      await expect(home.getByRole("button", { name: "키 넣기", exact: true })).toHaveCount(0);
      assert.equal(await home.locator(".operation-board").evaluate(el => getComputedStyle(el).backgroundColor), "rgb(27, 42, 74)");
      await home.getByRole('link',{name:'작업 큐에서 모두 보기 →'}).click();
      const queue=page.locator('#view-jobs');
      await expect(queue.locator('.job-card').filter({hasText:'멈춤'}).first()).toBeVisible();
      // Older failures may be beyond the first 50 recent jobs. Filter the queue,
      // then verify that a navigation action remains a real link.
      await queue.getByRole('group',{name:'상태',exact:true}).getByRole('button',{name:'멈춤',exact:true}).click();
      const keyLink=queue.getByRole('link',{name:/설정에서 키 확인하기/}).first();
      await expect(keyLink).toBeVisible();
      await expect(keyLink).toHaveAttribute('href','/settings');
      const retry=queue.locator('.job-card').filter({has:page.locator(`a[href*="${fixture.retry_work_id}"]`)});
      await retry.getByRole('button',{name:'다시 실행',exact:true}).click();
      await poll(() => api("get", `/rag-work/${fixture.retry_work_id}`), work => work.job?.status === "done");
      await queue.getByRole('group',{name:'상태',exact:true}).getByRole('button',{name:'전체 상태',exact:true}).click();
      await go('home');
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
      await page.getByRole('button',{name:'용어',exact:true}).click();
      await page.getByRole('dialog',{name:'용어 사전'}).getByRole('button',{name:'처음 둘러보기 다시 보기'}).click();
      const tour=page.getByRole('complementary',{name:'처음 둘러보기'});
      const guide=await tour.boundingBox(),map=await home.locator('.transit-card').boundingBox();
      assert.ok(guide.y+guide.height<=map.y,'desktop tour must own space before the map');
      await page.setViewportSize({width:390,height:844});
      await tour.getByRole('button',{name:'다음 안내',exact:true}).click();
      await expect(home.locator('#home-question')).toBeInViewport({ratio:1});
      const sheet=await tour.boundingBox(),input=await home.locator('#home-question').boundingBox();
      assert.ok(input.y+input.height<=sheet.y,'mobile sheet must not cover its question target');
      await tour.getByRole('button',{name:'둘러보기 닫기',exact:true}).click();
      await page.setViewportSize({width:1440,height:1000});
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
