const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { expect } = require("playwright/test");

async function verifyFormGeometry(root) {
  const failures = await root.evaluate((modal) => {
    const failures = [];
    for (const input of modal.querySelectorAll('input[type="radio"], input[type="checkbox"]')) {
      const rect = input.getBoundingClientRect();
      if (rect.width && (rect.width > 24 || rect.height > 24 || rect.width < 10))
        failures.push(`${input.name || input.id}: control ${rect.width}x${rect.height}`);
    }
    for (const label of modal.querySelectorAll("label[for]"))
      if (!document.getElementById(label.htmlFor)) failures.push(`missing label target: ${label.htmlFor}`);
    for (const control of modal.querySelectorAll("[aria-describedby]"))
      for (const id of control.getAttribute("aria-describedby").split(/\s+/))
        if (!document.getElementById(id)) failures.push(`missing description: ${id}`);
    const body = modal.querySelector(".modal-body");
    if (body.scrollWidth > body.clientWidth + 1) failures.push("modal body overflows horizontally");
    for (const list of modal.querySelectorAll(".ui-option-list")) {
      const sizes = [...list.querySelectorAll("input")].map((input) => input.getBoundingClientRect());
      if (sizes.some((size) => Math.abs(size.width - sizes[0].width) > 0.1 || Math.abs(size.height - sizes[0].height) > 0.1))
        failures.push("inconsistent option controls");
    }
    for (const list of modal.querySelectorAll('[role="listbox"]:not([hidden])')) {
      const rect = list.getBoundingClientRect();
      const head = modal.querySelector(".modal-head").getBoundingClientRect();
      const foot = modal.querySelector(".modal-foot")?.getBoundingClientRect();
      if (rect.top < head.bottom - 1 || rect.bottom > Math.min(innerHeight, foot?.top ?? innerHeight) + 1
          || rect.left < 0 || rect.right > innerWidth) failures.push("combobox list outside visible body");
      const center = document.elementFromPoint(rect.left + rect.width / 2, rect.top + Math.min(12, rect.height / 2));
      if (!list.contains(center)) failures.push("combobox list is covered");
    }
    return failures;
  });
  assert.deepEqual(failures, []);
}

async function assertRadioStable(root) {
  const report=await root.getByLabel('이미 준비한 조각으로 시작하기',{exact:true}).evaluate(async radio=>{
    const modal=radio.closest('dialog');let removed=0;
    const observer=new MutationObserver(records=>{
      for(const record of records) for(const node of record.removedNodes)
        if(node===radio || node.contains?.(radio)) removed++;
    });
    observer.observe(document.body,{childList:true,subtree:true});
    await new Promise(resolve=>setTimeout(resolve,1000));
    observer.disconnect();
    return {removed,connected:radio.isConnected,same:document.getElementById(radio.id)===radio,open:modal.open};
  });
  assert.equal(report.removed,0,'no radio remount in one second without input');
  assert.ok(report.connected && report.same && report.open,'the same radio must remain mounted');
}

async function formScenarios({ page, go, click, dialog }) {
  const phase = process.env.UI_FORM_SCREENS || "after";
  const directory = path.join(process.cwd(), ".uitest/ui-refactor-screens", phase);
  fs.mkdirSync(directory, { recursive: true });
  try {
    for (const width of [1280, 390]) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
      for (const theme of ["light", "dark"]) {
        await page.evaluate((theme) => { document.documentElement.dataset.theme = theme; }, theme);
        for (const [key, view, trigger, title] of [
          ["experiment", "experiments", "새 실험", "새 실험"],
          ["chunking", "chunking", "조각 나누기", "조각 나누기"],
          ["embedding", "embedding", "검색용 변환·색인", "검색용 변환·색인"],
          ["search", "retrieval", "찾아보기", "찾아보기"],
          ["index", "retrieval", "원본 PDF로 공유 인덱스 만들기…", "원본 PDF로 공유 인덱스 만들기"],
        ]) {
          await go(view);
          if(['chunking','embedding','search'].includes(key))await click('고급: 이 단계만 따로 만들기',page.locator(`#view-${view} .page-head`));
          else await click(trigger);
          const root = dialog(title);
          await expect(root.locator(".modal-body")).toBeVisible();
          if (key === "index") await expect(root.locator("#build-cache-enabled")).toBeAttached();
          if (["chunking", "embedding", "search"].includes(key))
            await expect(root.locator(".version-picker-options input").first()).toBeAttached();
          const capture = async (suffix = "") => {
            if (phase !== "before") await verifyFormGeometry(root);
            await page.screenshot({ path: path.join(directory, `${key}${suffix}-${width}-${theme}.png`), fullPage: true, animations: "disabled" });
          };
          await capture();
          if (key === "index") {
            await root.locator("details:has(#build-cache-enabled) > summary").click();
            await root.locator("#build-cache-enabled").scrollIntoViewIfNeeded();
            await capture("-cache");
          }
          if (key === "experiment") {
            const submissions=[];
            const record=request=>{if(request.method()==='POST' && new URL(request.url()).pathname==='/api/experiments/plan')submissions.push(request.postData());};
            page.on('request',record);
            try {
            await root.locator("#exp-wizard-next").click();
            await root.locator("#exp-wizard-next").click();
            await expect(root.locator('#exp-wizard-heading')).toContainText('3/3');
            await expect(root.locator('#exp-plan-preview')).toContainText('실행 계획');
            await root.locator('summary').filter({hasText:'시작 설정과 준비한 데이터'}).click();
            await assertRadioStable(root);
            assert.deepEqual(submissions,[],'Next must not submit an experiment');
            await root.getByLabel("이미 준비한 조각으로 시작하기", { exact: true }).check();
            await assertRadioStable(root);
            assert.deepEqual(submissions,[],'choosing data must not submit an experiment');
            await expect(root).toBeVisible();
            await expect(root.getByLabel("이미 준비한 조각으로 시작하기",{exact:true})).toBeChecked();
            await expect(root.locator(".version-picker-options input").first()).toBeAttached();
            await capture("-data");
            await root.getByRole('button',{name:'이전',exact:true}).click();
            await root.getByRole('button',{name:'이전',exact:true}).click();
            await root.locator("#exp-new-stage").selectOption("chunking");
            const combo = root.locator("#exp-new-value-search");
            await combo.fill("");
            await expect(root.getByRole("listbox")).toBeVisible();
            // HEAD needs a manual scroll for capture; final geometry tests the component itself.
            if (phase === "before") await root.getByRole("listbox").scrollIntoViewIfNeeded();
            await capture("-combo");
            if (phase !== "before") {
              const activeBefore = await combo.getAttribute("aria-activedescendant");
              for (const key of ["ArrowDown", "Enter", "Escape"])
                await combo.dispatchEvent("keydown", { key, isComposing: true });
              await expect(combo).toHaveAttribute("aria-expanded", "true");
              assert.equal(await combo.getAttribute("aria-activedescendant"), activeBefore);
              await page.keyboard.press("ArrowDown");
              const activeId = await combo.getAttribute("aria-activedescendant");
              const selectedName = await page.locator(`[id="${activeId}"]`).textContent();
              await page.keyboard.press("Enter");
              await expect(combo).toHaveValue(selectedName);
              await expect(combo).toHaveAttribute("aria-expanded", "false");
              await combo.fill("");
              await expect(combo).toHaveAttribute("aria-expanded", "true");
              await page.keyboard.press("Escape");
              await expect(combo).toHaveAttribute("aria-expanded", "false");
              await expect(root).toBeVisible();
            }
            } finally { page.off('request',record); }
          }
          await click("취소", root);
        }
      }
    }
  } finally {
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.evaluate(() => { delete document.documentElement.dataset.theme; });
  }
}
module.exports = { formScenarios, verifyFormGeometry };
