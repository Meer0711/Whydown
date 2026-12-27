import react from "@vitejs/plugin-react";
import { viteSingleFile } from "vite-plugin-singlefile";
import { defineConfig } from "vitest/config";

// `npm run build` makes the normal site, served by the API.
// `npm run build:demo` makes one self-contained page that replays recorded investigations.
/** Links shared on LinkedIn and elsewhere need the full address of the picture. Vercel gives the address while building. */
const site = process.env.VERCEL_PROJECT_PRODUCTION_URL;
const preview = {
  name: "preview-picture",
  transformIndexHtml: () => (site ? [
    { tag: "meta", attrs: { property: "og:url", content: `https://${site}/` }, injectTo: "head" as const },
    { tag: "meta", attrs: { property: "og:image", content: `https://${site}/preview.png` }, injectTo: "head" as const },
    { tag: "meta", attrs: { property: "og:image:width", content: "1200" }, injectTo: "head" as const },
    { tag: "meta", attrs: { property: "og:image:height", content: "630" }, injectTo: "head" as const },
    { tag: "meta", attrs: { name: "twitter:card", content: "summary_large_image" }, injectTo: "head" as const },
  ] : []),
};

export default defineConfig(({ mode }) => ({
  plugins: [react(), preview, ...(mode === "demo" ? [viteSingleFile()] : [])],
  build: { outDir: mode === "demo" ? "dist-demo" : "dist", chunkSizeWarningLimit: 1400 },
  server: { proxy: { "/api": "http://localhost:8000" } },
  test: { environment: "jsdom", include: ["src/**/*.test.ts"] },
}));
