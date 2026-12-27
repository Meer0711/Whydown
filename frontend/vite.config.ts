import react from "@vitejs/plugin-react";
import { viteSingleFile } from "vite-plugin-singlefile";
import { defineConfig } from "vitest/config";

// `npm run build` makes the normal site, served by the API.
// `npm run build:demo` makes one self-contained page that replays recorded investigations.
export default defineConfig(({ mode }) => ({
  plugins: [react(), ...(mode === "demo" ? [viteSingleFile()] : [])],
  build: { outDir: mode === "demo" ? "dist-demo" : "dist", chunkSizeWarningLimit: 1400 },
  server: { proxy: { "/api": "http://localhost:8000" } },
  test: { environment: "jsdom", include: ["src/**/*.test.ts"] },
}));
