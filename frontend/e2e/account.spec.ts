import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const SITE = "http://127.0.0.1:8011";
const PASSWORD = "blue kettle 42";

test("set up a workspace, invite a viewer, and keep data private", async ({ browser }) => {
  const errors: string[] = [];
  const open = async () => {
    const page = await (await browser.newContext({ baseURL: SITE, reducedMotion: "reduce" })).newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    return page;
  };
  const stamp = Date.now();
  const owner = await open();
  await owner.goto("/");
  await owner.locator("#nav-bring").click(); // asks to sign in first
  const setUp = owner.getByRole("button", { name: "Set up a new workspace" });
  if (await setUp.isVisible()) await setUp.click();
  await owner.getByLabel("Workspace name").fill("Bluegum team");
  await owner.getByLabel("Setup code").fill("let me in");
  await owner.getByLabel("Your name").fill("Meg");
  await owner.getByLabel("Email").fill(`meg${stamp}@x.test`);
  await owner.getByLabel(/^Password/).fill(PASSWORD);
  expect((await new AxeBuilder({ page: owner }).analyze()).violations.map((v) => v.id)).toEqual([]);
  await owner.getByRole("button", { name: "Create account" }).click();
  await expect(owner.locator("#nav-account")).toHaveText("Meg");

  await owner.locator("#nav-bring").click();
  await owner.getByRole("button", { name: /Patients cannot book/ }).click();
  await owner.getByRole("button", { name: "Find out what is wrong" }).click();
  await owner.locator("#skip").click();
  await expect(owner.locator("h1")).toHaveText("Doctor rosters ran out of memory");
  const incident = owner.url();

  await owner.locator("#nav-account").click();
  await owner.locator("#invite-role").selectOption("viewer");
  await owner.getByRole("button", { name: "Make an invitation link" }).click();
  const invite = await owner.getByLabel(/Send them this link/).inputValue();
  expect((await new AxeBuilder({ page: owner }).analyze()).violations.map((v) => v.id)).toEqual([]);

  const viewer = await open();
  await viewer.goto(invite);
  await expect(viewer.locator("h1")).toHaveText("Join your team");
  await viewer.getByLabel("Your name").fill("Vik");
  await viewer.getByLabel("Email").fill(`vik${stamp}@x.test`);
  await viewer.getByLabel(/^Password/).fill(PASSWORD);
  await viewer.getByRole("button", { name: "Create account" }).click();
  await viewer.locator("#nav-history").click();
  await viewer.getByRole("button", { name: "Doctor rosters ran out of memory" }).click();
  await expect(viewer.getByRole("tab", { name: "Impact" })).toBeVisible();
  await expect(viewer.locator("#approve")).toHaveCount(0); // viewers look, editors decide

  const stranger = await open();
  await stranger.goto(incident);
  await expect(stranger.getByRole("alert")).toContainText("does not exist");

  await owner.getByRole("button", { name: "Sign out" }).click();
  await expect(owner.locator("#nav-account")).toHaveText("Sign in");
  await owner.getByLabel("Email").fill(`meg${stamp}@x.test`);
  await owner.getByLabel("Password").fill("wrong password");
  await owner.getByRole("button", { name: "Sign in", exact: true }).last().click();
  await expect(owner.getByRole("alert")).toContainText("not right");
  expect(errors).toEqual([]);
});
