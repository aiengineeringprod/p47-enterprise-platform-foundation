// Captures the running stack with Playwright. Run with node directly (not npx):
//   P47_BASE_URL=http://127.0.0.1:5247 node scripts/screenshots.mjs <output-dir>
import { chromium } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import path from "node:path";

const base = process.env.P47_BASE_URL || "http://127.0.0.1:5247";
const outDir = path.resolve(process.argv[2] || "docs/screenshots");
await mkdir(outDir, { recursive: true });

const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, reducedMotion: "reduce" });
const page = await context.newPage();
const shot = async (name, full = true) => {
  await page.screenshot({ path: path.join(outDir, `${name}.png`), fullPage: full });
  console.log("saved", name);
};
const nav = (label) => page.getByRole("button", { name: label, exact: true }).first().click();

await page.goto(base);
await page.getByText("Checkout API").waitFor();
await shot("tenant-workspace-acme");

await page.getByRole("radio", { name: /Globex Labs/ }).click();
await page.getByText("Lab scheduler").waitFor();
await page.getByRole("button", { name: "Read another tenant's resource" }).click();
await page.getByText(/Refused:/).waitFor();
await shot("tenant-workspace-globex-refusal");

await nav("Audit Trail");
await page.getByRole("heading", { name: "Audit Trail" }).waitFor();
await shot("audit-trail");

await nav("Feature Flags");
await page.getByRole("switch").first().waitFor();
await shot("feature-flags");

await nav("Config & Health");
await page.getByText("ready", { exact: true }).waitFor();
await page.getByRole("table", { name: "Effective configuration" }).waitFor();
await shot("config-health");

await nav("About this Project");
await page.getByRole("heading", { name: "About this Project" }).waitFor();
await shot("knowledge-about");

await nav("Code Explained");
await page.getByText("Read the code that is actually running").waitFor();
await page.getByText("import").first().waitFor();
await shot("knowledge-code-explained");

await nav("Tools & Frameworks");
await shot("knowledge-tools");

await nav("Term Glossary");
await shot("knowledge-glossary");

await nav("API Explorer");
await page.getByRole("table", { name: "API operations" }).waitFor();
await shot("api-explorer");

await nav("Check My Understanding");
await page.getByRole("button", { name: "Tenant isolation" }).click();
await shot("check-my-understanding");

const mobile = await browser.newContext({ viewport: { width: 390, height: 844 }, reducedMotion: "reduce", isMobile: true });
const phone = await mobile.newPage();
await phone.goto(base);
await phone.getByText("Checkout API").waitFor();
await phone.screenshot({ path: path.join(outDir, "mobile-tenant-workspace.png"), fullPage: false });
console.log("saved mobile-tenant-workspace");
await browser.close();
