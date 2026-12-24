import { defineConfig } from "@playwright/test";

const PORT = 8124;

export default defineConfig({
  testDir: "e2e",
  timeout: 360_000,
  use: { baseURL: `http://127.0.0.1:${PORT}`, viewport: { width: 1280, height: 720 } },
  webServer: {
    // Its own save file, so that a test never touches the player's races.
    command: `uv run python -m f1game.play --no-browser --port ${PORT} --saves web/test-results/races.sqlite`,
    cwd: "..",
    url: `http://127.0.0.1:${PORT}`,
    timeout: 120_000,
  },
});
