import AxeBuilder from "@axe-core/playwright";
import { readdirSync, readFileSync } from "node:fs";
import { expect, type Page, test } from "@playwright/test";

const errors: string[] = [];
test.beforeEach(async ({ page }) => {
  errors.length = 0;
  page.on("pageerror", (e) => errors.push(e.message));
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
});
test.afterEach(() => expect(errors).toEqual([]));
const accessible = async (page: Page) => expect((await new AxeBuilder({ page }).analyze()).violations.map((v) => `${v.id} ${v.nodes[0]?.target}`)).toEqual([]);
const FOLDER = "../backend/whydown/samples/fernhollow-leaky-release";

/** The recorded outage, moved so that it ended two hours ago. */
const recent = () => {
  const text = readdirSync(FOLDER).map((f) => [f, readFileSync(`${FOLDER}/${f}`, "utf8")] as const);
  const stamp = /20\d\d-\d\d-\d\dT[\d:.]+Z/g;
  const newest = Math.max(...text.find(([f]) => f === "metrics.csv")![1].match(stamp)!.map((t) => Date.parse(t)));
  const move = Date.now() - 7_200_000 - newest;
  return text.map(([name, body]) => ({ name, mimeType: "text/csv", buffer: Buffer.from(body.replace(stamp, (t) => new Date(Date.parse(t) + move).toISOString())) }));
};

test("the long charts start with an honest empty page and an example month", async ({ page }) => {
  await page.getByRole("button", { name: /Fernhollow.*Orders fail/ }).click();
  await expect(page.locator("h1")).toHaveText("Fernhollow Market");
  await page.locator("#nav-trends").click();
  await expect(page.locator("#no-history")).toContainText("only 10 minutes");
  await accessible(page);
  await page.locator("#see-example").click();
  await expect(page.locator(".fresh")).toContainText("made-up numbers");
  const chart = page.getByRole("slider", { name: /Requests that fail, All customers/ });
  await expect(chart).toBeVisible();
  await chart.focus();
  await page.keyboard.press("ArrowLeft");
  await expect(chart).toHaveAttribute("aria-valuetext", /\d+ \w+|\w+ \d+.*%/);
  await accessible(page);
  for (const days of [1, 7, 90]) {
    await page.locator(`#days-${days}`).click();
    await expect(page.locator(".kpis")).toContainText("%");
  }
  await page.locator("#worst").getByRole("button", { name: "Pricing" }).click();
  await expect(page.getByRole("slider", { name: /Requests that fail, Pricing/ })).toBeVisible();
  await page.getByRole("button", { name: "Show as table" }).click();
  await expect(page.locator("table").first()).toContainText("Response time");
  await page.setViewportSize({ width: 360, height: 740 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
});

test("an upload adds its hours to the long charts", async ({ page }) => {
  await page.locator("#nav-bring").click();
  await page.getByLabel("Company name").fill(`Corner shop ${Date.now()}`);
  await page.locator("#files").setInputFiles(recent());
  await expect(page.locator(".kpis .bad")).toBeVisible();
  await expect(page.locator('[data-widget="month"]')).toContainText("of customer requests worked");
  await page.locator("#open-trends").click();
  await expect(page.locator(".kpis")).toContainText("2,340");
  await expect(page.locator(".trends")).toContainText("Gaps are left empty");
  await expect(page.locator(".chart circle")).toHaveCount(3); // one measured hour is a dot, not an empty chart
  await page.locator("#days-1").click();
  await expect(page.locator("#worst")).toContainText("Website");
});

test("the assistant answers, shows its clues, and keeps the conversation", async ({ page }) => {
  await page.locator("#nav-chat").click();
  await expect(page.locator("#chat-text")).toBeDisabled();
  await page.getByRole("button", { name: "Use an example" }).click();
  await expect(page.locator(".talkroom h1")).toHaveText("Assistant");
  await expect(page.locator(".turns")).toContainText("built-in rules");
  await accessible(page);
  await page.getByRole("button", { name: "How are things now?" }).click();
  await expect(page.locator(".said")).toContainText("2,340 customer requests failed");
  await page.locator("#chat-text").fill("What is the cause?");
  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: "Find out what is wrong" }).click();
  await page.locator("#skip").click();
  await expect(page.locator("#approve")).toBeVisible();
  await page.locator("#nav-chat").click();
  await expect(page.locator(".chat aside li")).toHaveCount(1); // the earlier talk was kept
  await page.locator(".chat aside li button").first().click();
  await expect(page.locator(".asked")).toHaveCount(2);
  await page.locator("#chat-text").fill("Why did it break?");
  await page.locator("#chat-send").click();
  await expect(page.locator(".said").last()).toContainText("update broke Stock room");
  await page.getByText("What this rests on").click();
  await expect(page.locator(".said").last()).toContainText("updated just before the trouble began");
  await accessible(page);
  await page.reload();
  await page.locator("#nav-chat").click();
  await page.getByRole("button", { name: /^Delete the conversation/ }).click();
  await expect(page.locator(".chat aside")).toHaveCount(0);
  await page.setViewportSize({ width: 360, height: 740 });
  await expect(page.locator("#chat-send")).toBeInViewport();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
});

// eslint-disable-next-line
test("move, widen, hide and restore the boxes on the overview", async ({ page }) => {
  await page.getByRole("button", { name: /Fernhollow.*Orders fail/ }).click();
  const order = () => page.locator("[data-widget]").evaluateAll((all) => all.map((w) => (w as HTMLElement).dataset.widget));
  await expect.poll(order).toEqual(["chart", "attention", "map", "recent", "month"]);
  await page.locator("#arrange").click();
  await accessible(page);
  const grip = page.locator('[data-widget="map"] .grip strong');
  await grip.scrollIntoViewIfNeeded();
  const from = (await grip.boundingBox())!, to = (await page.locator('[data-widget="attention"]').boundingBox())!;
  await page.mouse.move(from.x + 20, from.y + 8); // the way a hand moves a mouse
  await page.mouse.down();
  await page.mouse.move(from.x + 30, from.y + 2, { steps: 3 });
  await page.mouse.move(to.x + to.width / 2, Math.max(to.y + to.height / 2, 90), { steps: 8 });
  await page.mouse.up();
  await expect.poll(order).toEqual(["chart", "map", "attention", "recent", "month"]);
  await page.getByRole("button", { name: "Move Map earlier" }).click();
  await expect.poll(order).toEqual(["map", "chart", "attention", "recent", "month"]);
  await page.getByRole("button", { name: "Move Needs attention earlier" }).focus();
  await page.keyboard.press("Enter");
  await expect.poll(order).toEqual(["map", "attention", "chart", "recent", "month"]);
  await page.getByLabel("Width of Map").selectOption("3");
  await page.getByRole("button", { name: "Hide Recent investigations" }).click();
  await page.locator("#done").click();
  await page.reload();
  await expect.poll(order).toEqual(["map", "attention", "chart", "month"]);
  await expect(page.locator('[data-widget="map"]')).toHaveClass(/s3/);
  await expect(page.locator(".preview canvas")).toBeVisible();
  await page.locator("#arrange").click();
  await page.getByRole("button", { name: "Show Recent investigations" }).click();
  await expect.poll(order).toContain("recent");
  await page.locator("#reset-layout").click();
  await expect.poll(order).toEqual(["chart", "attention", "map", "recent", "month"]);
});
