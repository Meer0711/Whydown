import AxeBuilder from "@axe-core/playwright";
import { readdirSync } from "node:fs";
import { expect, test } from "@playwright/test";

const errors: string[] = [];
test.beforeEach(async ({ page }) => {
  errors.length = 0;
  page.on("pageerror", (e) => errors.push(e.message));
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
});
test.afterEach(() => expect(errors).toEqual([]));

const files = (sample: string) => readdirSync(`../backend/whydown/samples/${sample}`).map((f) => `../backend/whydown/samples/${sample}/${f}`);

test("upload a broken day, find the cause, fix it, upload a new day, see that it worked", async ({ page }) => {
  await page.locator("#nav-bring").click();
  await page.getByLabel("Company name").fill("Fernhollow Market");
  await page.locator("#files").setInputFiles(files("fernhollow-leaky-release"));
  await expect(page.locator("h1")).toHaveText("Fernhollow Market");
  await expect(page.locator(".kpis .bad")).toContainText("in trouble");
  await page.locator("#investigate").click();
  await page.locator("#skip").click();
  await expect(page.locator("h1")).toHaveText("A new update broke Stock room");
  await expect(page.locator(".sure")).toContainText("Some evidence");
  await page.locator("#approve").click();
  await page.getByRole("button", { name: "We applied it" }).click();
  await page.locator("#check-files").setInputFiles(files("fernhollow-after-the-fix"));
  await page.locator("#skip").click();
  await expect(page.locator(".checked")).toContainText("The fix worked. The problem no longer shows.");
  await expect(async () => { // the old one is closed by itself, a moment later
    await page.locator("#overview").click();
    await page.locator("#nav-history").click();
    await expect(page.locator("main select").nth(1)).toHaveValue("done", { timeout: 2_000 });
  }).toPass({ timeout: 15_000 });
  // The company now shows its newest data, also after a reload.
  await page.locator("#overview").click();
  await expect(page.locator(".kpis .good")).toBeVisible();
  await page.goto("/");
  await expect(page.locator("h1")).toHaveText("Fernhollow Market");
});

test("a fix that did not work is called out", async ({ page }) => {
  await page.getByRole("button", { name: /Fernhollow.*Orders fail/ }).click();
  await page.locator("#investigate").click();
  await page.locator("#skip").click();
  await page.locator("#approve").click();
  await page.getByRole("button", { name: "We applied it" }).click();
  await page.locator("#check-files").setInputFiles(files("fernhollow-leaky-release"));
  await page.locator("#skip").click();
  await expect(page.locator(".checked.bad")).toContainText("has not worked yet");
});

test("trouble that is over is still explained", async ({ page }) => {
  await page.getByRole("button", { name: /Trouble that ended/ }).click();
  await expect(page.locator(".attention")).toContainText("There was trouble earlier");
  await page.locator("#investigate").click();
  await page.locator("#skip").click();
  await expect(page.locator(".badge")).toHaveText("Already over");
});

test("search with the keyboard, inspect a part, and read a chart", async ({ page }) => {
  await page.getByRole("button", { name: /Fernhollow.*Orders fail/ }).click();
  await expect(page.locator(".kpis .bad")).toBeVisible();
  const chart = page.getByRole("slider", { name: /Customer requests that fail/ });
  await chart.focus();
  await page.keyboard.press("ArrowLeft");
  await expect(chart).toHaveAttribute("aria-valuetext", /Minute \d+: \d/);
  await page.keyboard.press("Control+k");
  await page.keyboard.type("order database");
  await page.keyboard.press("Enter");
  await expect(page.locator(".part h2")).toHaveText("Order database");
  await page.locator("#view-as").selectOption("engineer");
  await page.getByRole("button", { name: "Close" }).click();
  await page.locator(".labels").getByText("Order database").click();
  await expect(page.locator(".part")).toContainText("Connections in use");
  await expect(page.locator(".part")).toContainText("too many clients already");
  await page.locator(".part").getByRole("button", { name: "Stock room" }).click();
  await expect(page.locator(".part h2")).toHaveText("Stock room");
  expect((await new AxeBuilder({ page }).analyze()).violations.map((v) => `${v.id} ${v.nodes[0]?.target}`)).toEqual([]);
});

test("zoom, resize the text, and fold the menu", async ({ page }) => {
  await page.locator("#practice").click();
  await page.getByRole("button", { name: "Zoom in" }).click();
  await page.getByRole("button", { name: "Whole map" }).click();
  await expect(page.getByRole("button", { name: "Zoom out" })).toBeDisabled();
  const divider = page.getByRole("separator");
  await divider.focus();
  await page.keyboard.press("ArrowRight");
  await expect(divider).toHaveAttribute("aria-valuenow", "420");
  await page.getByRole("button", { name: /Make smaller/ }).click();
  await expect(page.locator(".sidebar.narrow")).toBeVisible();
  await page.reload();
  await expect(page.locator(".sidebar.narrow")).toBeVisible();
});

for (const [name, width, height] of [["phone", 360, 740], ["tablet", 820, 1180], ["wide screen", 1920, 1080]] as const)
  test(`the overview fits a ${name}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await page.getByRole("button", { name: /Fernhollow.*Orders fail/ }).click();
    await expect(page.locator(".kpis .bad")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    if (width < 1080) {
      await page.locator("#menu").click();
      await page.locator("#nav-history").click();
      await expect(page.locator("h1")).toHaveText("Past investigations");
      await expect(page.locator(".sidebar")).toBeHidden();
    }
  });
