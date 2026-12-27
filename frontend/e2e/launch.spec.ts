import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import { createServer, type Server } from "node:net";

/** What a stranger goes through on the open website: look around, sign up, come back, leave. */
test.use({ baseURL: "http://127.0.0.1:8012" });
const PASSWORD = "blue kettle 42";
const letters: string[] = [];
let post: Server;
const errors: string[] = [];

test.beforeAll(async () => {
  post = createServer((socket) => { // a small mail server that only listens
    let body = "", reading = false;
    socket.on("error", () => undefined);
    socket.write("220 hi\r\n");
    socket.on("data", (data) => {
      const text = data.toString();
      if (reading) { body += text; if (body.endsWith("\r\n.\r\n")) { letters.push(body.replace(/=\r\n/g, "").replace(/=3D/g, "=")); body = ""; reading = false; socket.write("250 ok\r\n"); } return; }
      if (/^DATA/i.test(text)) { reading = true; socket.write("354 go\r\n"); } else socket.write(/^QUIT/i.test(text) ? "221 bye\r\n" : "250 ok\r\n");
    });
  });
  await new Promise<void>((done) => { post.listen(1025, "127.0.0.1", done); });
});
test.afterAll(() => { post.close(); });
test.beforeEach(async ({ page }) => {
  errors.length = 0;
  page.on("pageerror", (e) => errors.push(e.message));
  await page.emulateMedia({ reducedMotion: "reduce" });
});
test.afterEach(() => expect(errors).toEqual([]));

const accessible = async (page: Page) => expect((await new AxeBuilder({ page }).analyze()).violations.map((v) => `${v.id} ${v.nodes[0]?.target}`)).toEqual([]);
const link = async (purpose: string, before: number) => {
  await expect.poll(() => letters.slice(before).some((l) => l.includes(`#${purpose}-`))).toBe(true);
  return new RegExp(`http\\S+#${purpose}-[\\w-]+`).exec(letters.findLast((l) => l.includes(`#${purpose}-`))!)![0];
};

test("a visitor tries an example without an account, and gives feedback", async ({ page }) => {
  await page.goto("/");
  await accessible(page);
  await page.locator("#try").click();
  await expect(page.locator(".kpis .bad")).toContainText("in trouble");
  await page.locator("#investigate").click();
  await page.locator("#skip").click();
  await expect(page.locator("h1")).toHaveText("A new update broke Stock room");
  await expect(page.locator("#right")).toHaveCount(0); // judging needs an account
  await page.locator("#approve").click();
  await page.getByRole("button", { name: "We applied it" }).click();
  await page.getByRole("button", { name: "Load the data from after the fix" }).click();
  await page.locator("#skip").click();
  await expect(page.locator(".checked")).toContainText("The fix worked");

  await page.locator("#feedback").click();
  await page.locator(".stars label").nth(3).click();
  await page.getByLabel("What worked, and what did not?").fill("The map is clear.");
  await accessible(page);
  await page.getByRole("button", { name: "Send feedback" }).click();
  await expect(page.getByText("Your feedback was sent")).toBeVisible();
  await page.locator("dialog[open]").getByRole("button", { name: "Close" }).click();
  await page.locator("#legal").click();
  await expect(page.locator("h1")).toHaveText("Privacy and terms");
  await expect(page.locator(".panel")).toContainText("run by Test");
  await accessible(page);
  await page.goto("/#privacy");
  await expect(page.locator("h1")).toHaveText("Privacy and terms");
});

test("sign up by email, forget the password, and delete everything", async ({ page, browser }) => {
  const email = `ana${Date.now()}@x.test`;
  let before = letters.length;
  await page.goto("/");
  await page.locator("#sign-up").click();
  await expect(page.locator("h1")).toHaveText("Create your free account");
  await accessible(page);
  await page.getByLabel("Workspace name").fill("Orchard");
  await page.getByLabel("Your name").fill("Ana");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel(/^Password/).fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.locator("h1")).toHaveText("Check your email");
  const confirm = await link("confirm", before);
  const other = await (await browser.newContext()).newPage(); // people often open the link elsewhere
  await other.goto(confirm);
  await expect(other.locator("#nav-account")).toHaveText("Ana");
  await other.goto(confirm); // and sometimes open it twice
  await other.reload();
  await expect(other.locator("#nav-account")).toHaveText("Ana");

  before = letters.length;
  await page.getByRole("button", { name: "Back to sign in" }).click();
  await page.locator("#forgot").click();
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Send me a link" }).click();
  await expect(page.getByRole("status")).toContainText("on its way");
  await page.goto(await link("reset", before));
  await page.reload();
  await expect(page.locator("h1")).toHaveText("Choose a new password");
  await page.getByLabel(/^New password/).fill("green kettle 43");
  await page.getByRole("button", { name: "Save it and sign in" }).click();
  await expect(page.locator("#nav-account")).toHaveText("Ana");

  await page.locator("#nav-bring").click();
  await expect(page.getByLabel("Prometheus address")).toBeVisible();
  await accessible(page);
  await page.getByLabel("Prometheus address").fill("https://127.0.0.1:9999");
  await page.locator("#connect").click();
  await expect(page.locator(".live").getByRole("alert")).toContainText("could not read the monitoring system");
  await page.getByRole("button", { name: /Orders fail/ }).click();
  await page.locator("#investigate").click();
  await page.locator("#skip").click();
  await expect(page.locator("#right")).toBeVisible();
  await page.locator("#nav-history").click();
  await page.route("**/follow", async (route) => { await new Promise((r) => setTimeout(r, 800)); await route.continue(); }); // a slow line
  await page.getByLabel(/^Progress of/).first().selectOption("working");
  await page.getByLabel(/^Who looks after/).first().fill("Ana");
  await page.getByLabel(/^Who looks after/).first().blur();
  await accessible(page);
  await page.getByRole("button", { name: "Being fixed" }).click();
  await expect(page.locator(".past li")).toHaveCount(1);
  await page.waitForTimeout(2_000); // both changes have arrived by now
  await page.locator("#overview").click();
  await page.locator("#nav-history").click();
  await expect(page.getByLabel(/^Progress of/).first()).toHaveValue("working");
  await expect(page.getByLabel(/^Who looks after/).first()).toHaveValue("Ana");
  await page.locator("#alerts").click();
  await expect(page.locator(".drop")).toContainText("A new update broke Stock room");
  await accessible(page);
  await page.keyboard.press("Escape");

  await page.locator("#nav-account").click();
  await page.getByText("Where you are signed in").click();
  await expect(page.locator(".panel")).toContainText("(this one)");
  await page.getByText("Download or delete your data").click();
  await accessible(page);
  const saved = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download all data" }).click();
  expect((await saved).suggestedFilename()).toBe("whydown-data.zip");
  await page.getByLabel("Your password, to be sure").fill("green kettle 43");
  await page.locator("#erase").click();
  await expect(page.locator("#nav-account")).toHaveText("Sign in");
  await expect(page.locator("#company")).not.toContainText("Fernhollow");
});

test("a live system refreshes by itself and says when the connection is lost", async ({ page }) => {
  await page.clock.install();
  const sample = await (await page.request.post("/api/companies/samples/fernhollow-leaky-release")).json() as { id: string };
  const overview = await (await page.request.get(`/api/companies/${sample.id}/overview`)).json() as object;
  let asked = 0, down = false;
  await page.route("**/api/options", async (route) => { const r = await route.fetch(); await route.fulfill({ json: { ...(await r.json() as object), live: "Orchard" } }); });
  await page.route("**/api/companies/live", (route) => (down ? route.fulfill({ status: 422, json: { detail: "I could not read the monitoring system." } }) : route.fulfill({ json: { ...sample, id: "live", name: "Orchard", live: true, example: false, ended_at: Date.now() / 1000 } })));
  await page.route("**/api/companies/live/overview", (route) => { asked++; return route.fulfill({ json: overview }); });
  await page.goto("/");
  await page.locator("#company").selectOption("live");
  await expect(page.locator(".fresh")).toContainText("Live");
  await accessible(page);
  const first = asked;
  await page.clock.runFor(61_000);
  await expect.poll(() => asked).toBeGreaterThan(first);
  down = true;
  await page.clock.runFor(61_000);
  await expect(page.locator(".fresh")).toContainText("Connection lost");
  await expect(page.locator(".kpis .bad")).toBeVisible(); // the last picture stays, clearly marked
  down = false;
  await page.locator("#renew").click();
  await expect(page.locator(".fresh strong")).toHaveText("Live");
  await page.locator("#pace").selectOption("0");
  const calm = asked;
  await page.clock.runFor(300_000);
  expect(asked).toBe(calm);
});

test("numbers lead to details, and every view says what is not known", async ({ page }) => {
  await page.goto("/");
  await page.locator("#try").click();
  await page.locator("#chart-part").selectOption({ label: "Checkout" });
  await page.locator("#chart-measure").selectOption("latency");
  await expect(page.getByRole("slider", { name: /Response time, Checkout/ })).toBeVisible();
  await page.locator("#view-as").selectOption("business");
  await expect(page.locator("#business")).toContainText("customer requests failed");
  await accessible(page);
  await page.locator("#kpi-status").click();
  await expect(page.locator(".list")).toContainText("Stock room");
  await expect(page.locator("#trouble")).toBeChecked();
  await page.locator("#as-3d").click();
  await expect(page.locator(".labels .unknown").first()).toContainText("no data");
  await expect(page.locator(".legend")).toContainText("No data");
  await page.locator("#as-2d").click();
  await page.locator(".flatmap g", { hasText: "Stock room" }).click();
  await expect(page.locator(".part h2")).toHaveText("Stock room");
  await expect(page.locator(".flatmap g.off").first()).toBeVisible();
  await accessible(page);
  await page.setViewportSize({ width: 360, height: 740 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
});
