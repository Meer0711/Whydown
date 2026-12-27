import { defineConfig } from "@playwright/test";

// Runs against the real app: build the site first, then `npm run e2e`.
export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:8010",
    launchOptions: {
      executablePath: process.env.CHROME_PATH, // optional: use a browser that is already installed
      args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
    },
  },
  webServer: [server(8010), server(8011, { WHYDOWN_ACCOUNTS: "true", WHYDOWN_SETUP_CODE: "let me in", WHYDOWN_PUBLIC_URL: "http://127.0.0.1:8011" }),
    server(8012, {
      WHYDOWN_ACCOUNTS: "true", WHYDOWN_SIGNUP: "open", WHYDOWN_PUBLIC_URL: "http://127.0.0.1:8012", WHYDOWN_SECRET_KEY: "k".repeat(40), WHYDOWN_OPERATOR: "Test",
      WHYDOWN_SMTP_HOST: "127.0.0.1", WHYDOWN_SMTP_PORT: "1025", WHYDOWN_MAIL_FROM: "Whydown <hi@w.test>", WHYDOWN_CONTACT_EMAIL: "host@w.test",
    })],
});

function server(port: number, more: Record<string, string> = {}) {
  const python = process.env.PYTHON ?? "python";
  return {
    command: `${python} -m uvicorn whydown.main:app --port ${port} --timeout-graceful-shutdown 2 --log-level warning`,
    cwd: "../backend",
    url: `http://127.0.0.1:${port}/readyz`,
    env: {
      WHYDOWN_DATABASE_URL: `sqlite+aiosqlite:///./e2e-${port}.db`, WHYDOWN_SITE_DIR: "../frontend/dist",
      WHYDOWN_REQUESTS_PER_MINUTE: "10000", ...more,
    },
  };
}
