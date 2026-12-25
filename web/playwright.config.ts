import { defineConfig } from "@playwright/test";

const PORT = 8124;
const HOSTED_PORT = 8125;

export default defineConfig({
  testDir: "e2e",
  timeout: 360_000,
  use: { viewport: { width: 1280, height: 720 } },
  // The same race is played in both forms of the game.
  projects: [
    { name: "server", use: { baseURL: `http://127.0.0.1:${PORT}` } },
    { name: "hosted", use: { baseURL: `http://127.0.0.1:${HOSTED_PORT}` } },
  ],
  webServer: [
    {
      // Its own save file, so that a test never touches the player's races.
      command: `uv run python -m f1game.play --no-browser --port ${PORT} --saves web/test-results/races.sqlite`,
      cwd: "..",
      url: `http://127.0.0.1:${PORT}`,
      timeout: 120_000,
    },
    {
      command: `npm run build:static && npm run preview:static -- --host 127.0.0.1 --port ${HOSTED_PORT} --strictPort`,
      url: `http://127.0.0.1:${HOSTED_PORT}`,
      timeout: 120_000,
    },
  ],
});
