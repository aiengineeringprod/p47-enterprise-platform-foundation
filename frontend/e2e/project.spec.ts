import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { join } from "node:path";

// Runs against the live stack (UI on 5247 proxying the API on 8247). Requires a seeded database.
test("tenant switch changes what is visible, and the boundary holds", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Tenant Workspace" })).toBeVisible();
  await expect(page.getByText("Checkout API")).toBeVisible();

  await page.getByRole("radio", { name: /Globex Labs/ }).click();
  await expect(page.getByText("Lab scheduler")).toBeVisible();
  await expect(page.getByText("Checkout API")).toHaveCount(0);

  await page.getByRole("button", { name: "Read another tenant's resource" }).click();
  await expect(page.getByText(/Refused:/)).toBeVisible();
  const folder = process.env.P47_SCREENSHOT_DIR || "../docs/screenshots";
  mkdirSync(folder, { recursive: true });
  await page.screenshot({ path: join(folder, "container-tenant-boundary.png"), fullPage: true });
});

test("audit trail, feature flags and config are reachable from the menu", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Audit Trail" }).click();
  await expect(page.getByRole("heading", { name: "Audit Trail" })).toBeVisible();
  await page.getByRole("button", { name: "Feature Flags" }).click();
  await expect(page.getByRole("switch").first()).toBeVisible();
  await page.getByRole("button", { name: "Config & Health" }).click();
  await expect(page.getByRole("heading", { name: "Effective configuration" })).toBeVisible();
});

test("knowledge base menu order and quiz scoring", async ({ page }) => {
  await page.goto("/");
  const labels = await page.locator(".nav-item").allInnerTexts();
  const order = ["About this Project", "From the Book", "Code Explained", "Tools & Frameworks", "Term Glossary", "API Explorer", "Check My Understanding"];
  let cursor = 0;
  for (const label of labels.map((text) => text.trim())) {
    if (label === order[cursor]) cursor += 1;
  }
  expect(cursor).toBe(order.length);

  await page.getByRole("button", { name: "Check My Understanding" }).click();
  await page.getByRole("button", { name: "Tenant isolation" }).click();
  const questions = page.locator("article.question");
  const count = await questions.count();
  expect(count).toBeGreaterThanOrEqual(7);
  for (let i = 0; i < count; i += 1) {
    await questions.nth(i).locator("button").first().click();
  }
  await page.getByRole("button", { name: /Check all/ }).click();
  await expect(page.getByRole("heading", { name: /correct$/ })).toBeVisible();
});

test("API Explorer lists live operations", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "API Explorer" }).click();
  await expect(page.getByRole("table", { name: "API operations" }).getByText("/api/v1/resources").first()).toBeVisible();
});
