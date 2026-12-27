import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

let errors: string[] = [];
test.beforeEach(({ page }) => {
  errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
});
test.afterEach(() => expect(errors).toEqual([]));

const problems = (page: Page) => page.locator(".problems button");
async function answer(page: Page, title: string) {
  await problems(page).filter({ hasText: title }).click();
  await page.getByRole("button", { name: "Skip to the answer" }).click();
  await expect(page.locator(".panel.answer")).toBeVisible();
}

test("every problem gets an answer, a fix, and a fresh start", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  await page.locator("#practice").click();
  await expect(problems(page)).toHaveCount(13);
  for (const title of await page.locator(".problems strong").allTextContents()) {
    await answer(page, title);
    const approve = page.getByRole("button", { name: "Approve this fix" });
    if (title === "Nothing is wrong") await expect(page.locator("h1")).toHaveText("Everything is working normally");
    else { await approve.click(); await expect(page.locator("h1")).toHaveText("The shop is working again"); }
    await page.getByRole("button", { name: "Try another problem" }).click();
  }
});

test("works with only a keyboard", async ({ page }) => {
  await page.goto("/");
  await page.locator("#practice").click();
  await problems(page).first().focus();
  await page.keyboard.press("Enter");
  await page.locator("#skip").focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("h1")).toBeFocused(); // screen readers start at the answer
  await page.locator("#about").focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("dialog[open]")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator("dialog[open]")).toBeHidden();
});

test("still useful on a device without 3D", async ({ page }) => {
  await page.addInitScript(() => {
    const original = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (this: HTMLCanvasElement, kind: string, ...rest: unknown[]) {
      return kind.startsWith("webgl") ? null : (original as never as (...a: unknown[]) => unknown).call(this, kind, ...rest);
    } as never;
  });
  await page.goto("/");
  await page.locator("#practice").click();
  await answer(page, "Nobody can pay");
  await expect(page.locator(".flat .labels .cause")).toHaveText("Bank");
});

for (const [name, width, height] of [["small phone", 320, 568], ["phone", 390, 844], ["phone on its side", 844, 390], ["tablet", 768, 1024], ["wide screen", 1920, 1080]] as const) {
  test(`fits a ${name}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await page.goto("/");
    await page.locator("#practice").click();
    await answer(page, "Orders cannot be saved");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    const approve = page.getByRole("button", { name: "Approve this fix" });
    await approve.scrollIntoViewIfNeeded();
    await expect(approve).toBeInViewport({ ratio: 1 });
    await expect(page.locator("canvas")).toBeInViewport({ ratio: 0.5 });
  });
}

for (const colorScheme of ["light", "dark"] as const) {
  test(`has no accessibility problems (${colorScheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
    await page.goto("/");
    await page.locator("#practice").click();
    await expect(problems(page)).toHaveCount(13);
    const check = async (where: string) => {
      const { violations } = await new AxeBuilder({ page }).analyze();
      expect(violations.map((v) => `${where}: ${v.id} ${v.nodes.map((n) => n.target).join(" ")}`)).toEqual([]);
    };
    await check("choose");
    await page.locator("#overview").click();
    await check("welcome");
    await page.locator("#practice").click();
    await problems(page).first().click();
    await page.waitForTimeout(400);
    await check("watching");
    await page.locator("#skip").click();
    await check("answer");
    for (const tab of ["Impact", "Clues", "Ask"]) {
      await page.getByRole("tab", { name: tab }).click();
      if (tab === "Clues") await page.locator("#technical").click();
      if (tab === "Ask") { await page.locator(".chips button").first().click(); await expect(page.locator("dd")).toBeVisible(); }
      await check(tab);
    }
    await page.locator("#as-2d").click();
    await check("2D map");
    await page.locator("#as-list").click();
    await check("list");
    await page.getByRole("tab", { name: "Answer" }).click();
    await page.locator("#approve").click();
    await check("fixed");
    await page.locator("#about").click();
    await check("about");
  });
}

test("explains when the server is down, and recovers", async ({ page }) => {
  await page.route("**/api/shop", (r) => r.abort());
  await page.goto("/");
  await expect(page.getByRole("alert")).toContainText("Cannot reach the server");
  await page.unroute("**/api/shop");
  await page.getByRole("button", { name: "Try again" }).click();
  await page.locator("#practice").click();
  await expect(problems(page)).toHaveCount(13);
  await expect(page.getByRole("alert")).toBeHidden();
});

test("keeps going when the live connection fails for a moment", async ({ page }) => {
  let refusals = 2;
  await page.route("**/steps", (r) => (refusals-- > 0 ? r.fulfill({ status: 503, body: "" }) : r.continue()));
  await page.goto("/");
  await page.locator("#practice").click();
  await problems(page).first().click();
  await expect(page.locator(".trail li").first()).toBeVisible({ timeout: 10_000 });
  await page.locator("#skip").click();
  await expect(page.locator(".panel.answer")).toBeVisible({ timeout: 30_000 });
});

test("impatient clicking does no harm", async ({ page }) => {
  await page.goto("/");
  await page.locator("#practice").click();
  await expect(problems(page)).toHaveCount(13);
  await page.evaluate(() => { for (const b of [...document.querySelectorAll<HTMLButtonElement>(".problems button")].slice(0, 5)) b.click(); });
  await expect(page.locator(".panel.watching")).toBeVisible();
  await page.locator("#skip").dblclick();
  await expect(page.locator(".panel.answer")).toBeVisible();
  await expect(page.locator("#approve")).toBeEnabled();
  await page.evaluate(() => { const b = document.querySelector<HTMLButtonElement>("#approve"); b?.click(); b?.click(); });
  await expect(page.locator(".panel.fixed")).toBeVisible();
});

test("survives the graphics card dropping out", async ({ page }) => {
  await page.goto("/");
  await page.locator("#practice").click();
  await page.waitForTimeout(500);
  await page.evaluate(() => {
    const lose = document.querySelector("canvas")?.getContext("webgl2")?.getExtension("WEBGL_lose_context");
    lose?.loseContext();
    setTimeout(() => lose?.restoreContext(), 200);
  });
  await page.waitForTimeout(600);
  await answer(page, "Nobody can pay");
});
