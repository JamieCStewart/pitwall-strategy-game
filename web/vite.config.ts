import { createHash } from "node:crypto";
import { readdirSync, readFileSync } from "node:fs";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const game = new URL("src/game/", import.meta.url);
const version = createHash("sha256");
for (const name of readdirSync(game).sort())
  if (/\.(ts|json)$/.test(name) && !name.endsWith(".test.ts")) version.update(readFileSync(new URL(name, game)));

/** The headers Cloudflare will send, so that `vite preview` shows the hosted game as it will be. */
const headers = Object.fromEntries(
  readFileSync(new URL("public/_headers", import.meta.url), "utf8")
    .split(/^(?=\S)/m)
    .find((block) => block.startsWith("/*\n"))!
    .split("\n")
    .slice(1)
    .filter((line) => line.trim())
    .map((line) => line.trim().split(/:\s+(.*)/).slice(0, 2)),
);

// Two builds: the usual one talks to the Python server. `--mode static` runs the race in the page.
export default defineConfig(({ mode }) => {
  const hosted = mode === "static";
  return {
    plugins: [react()],
    define: { __GAME_VERSION__: JSON.stringify(version.digest("hex").slice(0, 16)) },
    publicDir: hosted ? "public" : false,
    // The parameters and track outlines are one large file, but small once compressed.
    build: { outDir: hosted ? "dist-static" : "dist", chunkSizeWarningLimit: 800 },
    server: { proxy: { "/api": "http://127.0.0.1:8000" } },
    preview: { headers },
  };
});
