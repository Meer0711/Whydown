import { expect, type Page, test } from "@playwright/test";

const errors: string[] = [];
test.beforeEach(async ({ page }) => {
  errors.length = 0;
  page.on("pageerror", (e) => errors.push(e.message));
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
});
test.afterEach(() => expect(errors).toEqual([]));

async function investigate(page: Page, sample: RegExp) {
  await page.locator("#nav-bring").click();
  await page.getByRole("button", { name: sample }).click();
  await page.getByRole("button", { name: "Find out what is wrong" }).click();
  await page.locator("#skip").click();
  await expect(page.locator(".panel.answer")).toBeVisible();
}

test("two problems at once are both shown, with impact, clues and answers", async ({ page }) => {
  await investigate(page, /Two things broke at once/);
  await expect(page.locator("h1")).toHaveText("A new update broke Pricing");
  await expect(page.locator(".second")).toContainText("Courier, an outside company");
  await page.keyboard.press("Tab");
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Impact" })).toHaveAttribute("aria-selected", "true");
  await expect(page.locator(".number")).toContainText("requests from customers failed");
  await page.getByLabel(/how many would have been an order/).fill("2");
  await page.getByLabel("Value of a typical order").fill("50");
  await expect(page.locator(".tab")).toContainText("in lost orders");
  await page.getByRole("tab", { name: "Ask" }).click();
  await page.getByLabel("Your question").fill("Is the Courier okay?");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.locator("dd")).toContainText("second, separate problem");
});

test("the replay goes back to when everything worked", async ({ page }) => {
  await investigate(page, /Patients cannot book/);
  const moment = page.getByLabel("Moment");
  await expect(moment).toHaveAttribute("aria-valuetext", /in trouble/);
  await moment.fill("5");
  await expect(moment).toHaveAttribute("aria-valuetext", /Minute 5. Everything measures normal/);
  await expect(page.locator(".labels .cause")).toHaveCount(0);
  await page.getByRole("button", { name: "Replay" }).click();
  await expect(page.getByRole("button", { name: "Pause" })).toBeVisible();
  await moment.fill(await moment.getAttribute("max") ?? "0");
  await expect(page.locator(".labels .cause")).toHaveText("Doctor rosters");
});

test("it remembers a problem and what helped", async ({ page }) => {
  await investigate(page, /Patients cannot book/);
  await page.getByRole("button", { name: "Yes", exact: true }).click();
  await page.getByLabel("What helped? (optional)").fill("Added more memory");
  await page.getByRole("button", { name: "Remember this" }).click();
  await expect(page.getByRole("status")).toContainText("remembered");
  await page.locator("#home").click();
  await investigate(page, /Patients cannot book/);
  await expect(page.locator(".panel")).toContainText("This has happened before");
  await expect(page.locator(".panel")).toContainText("Added more memory");
  await page.locator("#nav-history").click();
  await expect(page.locator(".panel")).toContainText("1 of 1 answers as right");
  await page.locator(".past .link").first().click();
  await expect(page.locator("h1")).toHaveText("Doctor rosters ran out of memory");
});

test("warns about what will fill up, and deletes data on request", async ({ page }) => {
  await page.locator("#nav-bring").click();
  await page.getByRole("button", { name: /filling up/ }).click();
  await expect(page.locator(".attention")).toContainText("Patient records will run out of storage space");
  await page.locator("#nav-map").click();
  await expect(page.locator(".warnings")).toContainText("Patient records");
  await page.getByRole("button", { name: "Delete this data" }).click();
  await page.getByRole("button", { name: "Yes, delete it" }).click();
  await expect(page.locator("h1")).toHaveText("Use your company’s data");
});

test("the report opens, and its files can be saved", async ({ page }) => {
  await investigate(page, /Patients cannot book/);
  await page.getByRole("button", { name: "Open the report" }).click();
  await expect(page.frameLocator("iframe").locator("h1")).toHaveText("Doctor rosters ran out of memory");
  for (const [name, file] of [["Save as text", "md"], ["Save the clues as a table", "csv"]] as const) {
    const saved = page.waitForEvent("download");
    await page.getByRole("button", { name }).click();
    expect((await saved).suggestedFilename()).toBe(`whydown-report.${file}`);
  }
  await page.getByRole("button", { name: "Close", exact: true }).click();
  await expect(page.locator("dialog.report")).toHaveCount(0);
});

test("a company with hundreds of parts gets a list to search", async ({ page }) => {
  const rows = ["time,service,metric,value"];
  for (let s = 0; s < 150; s++)
    for (let m = 0; m < 30; m++) rows.push(`2026-01-01T10:${String(m).padStart(2, "0")}:00Z,part-${s},errors,${s === 77 && m > 15 ? 40 : 0.1}`);
  await page.locator("#nav-bring").click();
  await page.locator("#files").setInputFiles({ name: "metrics.csv", mimeType: "text/csv", buffer: Buffer.from(rows.join("\n")) });
  await expect(page.locator(".attention")).toContainText("For better answers");
  await expect(page.locator(".list li")).toHaveCount(150);
  await page.getByLabel("Search parts").fill("part 7");
  await expect(page.locator(".list li")).toHaveCount(11);
  await page.getByLabel("Search parts").fill("");
  await page.getByRole("button", { name: "Find out what is wrong" }).click();
  await page.locator("#skip").click();
  await page.getByLabel("Only parts in trouble").check();
  await expect(page.locator(".list li")).toHaveCount(1);
});

test("a website check explains what it found", async ({ page }) => {
  await page.locator("#nav-site").click();
  await page.getByLabel("Website address").fill("localhost");
  await page.getByRole("button", { name: "Check it" }).click();
  await expect(page.getByRole("alert")).toContainText("Only public websites can be checked");
  const reply = { site: "shop.test", headline: "shop.test has a problem", checks: [{ name: "Address", ok: true, plain: "ok" }, { name: "Security certificate", ok: false, plain: "The certificate has expired." }] };
  await page.route("**/api/site-check", (r) => r.fulfill({ json: reply }));
  await page.getByRole("button", { name: "Check it" }).click();
  await expect(page.locator(".checks .bad")).toContainText("has expired");
});
