import { expect, test } from "@playwright/test";

/** SPEC M4: a full race from the first screen to the result, giving orders by mouse and keyboard. */
test("a full race can be played", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));

  await page.goto("/");
  await page.getByRole("button", { name: /Monza/ }).click();
  await page.getByRole("button", { name: /McLaren/ }).click();
  await page.getByRole("button", { name: "Start race" }).click();

  const lap = page.locator(".lap");
  const cars = page.locator(".car");
  await expect(lap).toHaveText("Lap 1/53");
  await expect(page.locator(".tower tbody tr")).toHaveCount(20);
  // Everything fits across the narrowest supported window.
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(1280);

  // An order given while paused stands at once, and can be withdrawn.
  await page.getByRole("button", { name: /^Pit .* for Hard/ }).first().click();
  await expect(cars.first().locator(".pit-status")).toContainText("Pitting");
  await page.keyboard.press("r");
  await expect(cars.first().locator(".pit-status")).toContainText("Can pit this lap");

  // The pit window and the track share a panel, and each shows where both cars would rejoin.
  const ghosts = page.locator('.ghost[visibility="visible"]');
  await expect(page.locator("svg.window")).toBeVisible();
  await expect(ghosts).toHaveCount(2);
  await page.keyboard.press("t");
  await expect(page.locator("svg.map")).toBeVisible();
  await expect(ghosts).toHaveCount(2);
  await page.getByRole("tab", { name: "Pit window" }).click();
  await page.keyboard.press("g");
  await expect(page.locator(".log")).toBeVisible();
  await page.keyboard.press("g");

  await page.keyboard.press("Space");
  await page.keyboard.press("4");
  await page.keyboard.press("j");
  await expect(cars.nth(1).getByRole("button", { name: /Push/ })).toHaveAttribute("aria-pressed", "true");
  await page.keyboard.press("k");

  const finish = page.getByRole("button", { name: "See the result" });
  const resume = page.getByRole("button", { name: /Resume/ });
  let ordered = false;
  let reloaded = false;
  while (!(await finish.isVisible())) {
    const now = Number((await lap.innerText()).match(/\d+/)![0]);
    if (!ordered && now >= 20) {
      ordered = true;
      expect(await page.locator(".tower .meter").count()).toBeGreaterThan(10);
      await page.keyboard.press("e");
      await page.keyboard.press("o");
    } else if (!reloaded && now >= 35) {
      reloaded = true; // a reload carries on with the same race
      await page.reload();
      await expect(lap).toHaveText(/Lap 3\d/);
      await page.keyboard.press("4");
    }
    if (await resume.isVisible()) await page.keyboard.press("Space");
    else if (await page.getByRole("button", { name: /^Start/ }).isVisible()) await page.keyboard.press("Space");
    await page.waitForTimeout(200);
  }
  await expect(finish).toBeFocused();
  await page.keyboard.press("Enter");

  await expect(page.getByRole("heading", { name: "What decided it" })).toBeVisible();
  expect(await page.locator(".moments li").count()).toBeGreaterThan(0);
  await expect(page.locator(".results tbody tr")).toHaveCount(20);
  await expect(page.locator(".results tr.own")).toHaveCount(2);
  await expect(page.locator(".outcome .mine")).toHaveCount(2);
  await expect(page.locator(".places path.reach")).toHaveCount(20);
  await page.getByRole("tab", { name: "Gaps by lap" }).click();
  await expect(page.locator(".gaps")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(1280);
  expect(errors).toEqual([]);
});
