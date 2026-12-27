import AxeBuilder from "@axe-core/playwright";
import { readdirSync } from "node:fs";
import { expect, test } from "@playwright/test";

const SAMPLES = "../backend/whydown/samples";
const errors: string[] = [];
test.beforeEach(async ({ page }) => {
  errors.length = 0;
  page.on("pageerror", (e) => errors.push(e.message));
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  await page.locator("#nav-bring").click();
});
test.afterEach(() => expect(errors).toEqual([]));

test("upload files, get your own map, get an answer", async ({ page }) => {
  const folder = `${SAMPLES}/outfitters-courier-outage`;
  await page.getByLabel("Company name").fill("Acme Tents");
  await page.locator("#files").setInputFiles(readdirSync(folder).map((f) => `${folder}/${f}`));
  await expect(page.locator("h1")).toHaveText("Acme Tents");
  await expect(page.locator(".labels button")).toHaveCount(19);
  await page.getByRole("button", { name: "Find out what is wrong" }).click();
  await page.locator("#skip").click();
  await expect(page.locator("h1")).toContainText("Courier, an outside company");
  await page.getByRole("button", { name: "Approve this fix" }).click();
  await expect(page.locator(".panel")).toContainText("never changes your systems");
});

test("the map leaves out what a company does not have", async ({ page }) => {
  await page.getByRole("button", { name: /Harbour Clinics.*Patients cannot book/ }).click();
  await expect(page.locator(".labels button")).toHaveCount(12);
  for (const absent of ["Payments", "Shopping cart", "Stock room", "Bank", "Emails"])
    await expect(page.locator(".labels").getByText(absent, { exact: true })).toHaveCount(0);
});

test("rename a part, change its shape, and keep it after a reload", async ({ page }) => {
  await page.getByRole("button", { name: /Harbour Clinics.*Patients cannot book/ }).click();
  await page.locator(".labels").getByText("Appointments").click();
  await page.getByRole("button", { name: "Rename or change shape" }).click();
  await page.getByLabel("Name", { exact: true }).fill("Bookings");
  await page.getByLabel("Shape").selectOption({ label: "Files" });
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.locator(".labels").getByText("Bookings")).toBeVisible();
  await page.getByRole("button", { name: "Find out what is wrong" }).click();
  await expect(page.locator("#skip")).toBeVisible();
  await page.reload();
  await expect(page.locator(".labels").getByText("Bookings")).toBeVisible();
  await page.locator("#skip").click();
  await expect(page.locator("h1")).toHaveText("Doctor rosters ran out of memory");
});

test("a team can report what machines cannot see", async ({ page }) => {
  await page.getByRole("button", { name: /Bluegum.*Everything looks normal/ }).click();
  await page.locator(".labels").getByText("Warehouse").click();
  await page.getByRole("button", { name: "Add a team update" }).click();
  await page.getByLabel("What happened?").fill("Conveyor belt is broken");
  await page.getByLabel("Your name (optional)").fill("Priya");
  await page.getByRole("button", { name: "Add update" }).click();
  await expect(page.getByRole("status")).toContainText("Update added");
  await page.getByRole("button", { name: "Find out what is wrong" }).click();
  await page.locator("#skip").click();
  await expect(page.locator("h1")).toHaveText("The Warehouse team reported a problem");
  await page.getByRole("tab", { name: "Clues" }).click();
  await expect(page.locator(".clues").first()).toContainText("Conveyor belt is broken (Priya)");
});

test("a wrong file is explained and can be corrected", async ({ page }) => {
  await page.locator("#files").setInputFiles({ name: "holiday.csv", mimeType: "text/csv", buffer: Buffer.from("a,b\n1,2") });
  await expect(page.getByRole("alert")).toContainText("Use these names");
  await page.getByRole("button", { name: "OK", exact: true }).click();
  await expect(page.locator("#files")).toBeAttached();
});

test("company pages have no accessibility problems and fit a phone", async ({ page }) => {
  const check = async () => expect((await new AxeBuilder({ page }).analyze()).violations.map((v) => v.id)).toEqual([]);
  await check();
  await page.setViewportSize({ width: 360, height: 740 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
  await page.getByRole("button", { name: /Bluegum.*Orders are failing/ }).click();
  await expect(page.locator("#investigate")).toBeVisible();
  await check();
});
