import assert from "node:assert/strict";
import { existsSync, mkdirSync } from "node:fs";
import { createHash } from "node:crypto";
import { chromium } from "playwright";
import { AxeBuilder } from "@axe-core/playwright";
const base = process.env.CHECK_URL || "http://127.0.0.1:8794";
const dump = process.env.SCREENSHOTS;
if (dump) mkdirSync(dump, { recursive: true });
const routes = [
  "/",
  "/papers/geometric-tensor-economics/",
  "/blog/bitcoin-price-discovery/",
  "/experiments/",
  "/proofs/",
  "/engine/",
];
const widths = (process.env.WIDTHS || "1440,375,390,430,768,1024")
  .split(",")
  .map(Number);
const browser = await chromium.launch(
  existsSync(chromium.executablePath()) ? {} : { channel: "chrome" },
);
const problems = [];
try {
  const response = await fetch(base + "/pdf/geometric-tensor-economics.pdf");
  assert.equal(response.status, 200);
  assert.equal(
    createHash("sha256")
      .update(Buffer.from(await response.arrayBuffer()))
      .digest("hex"),
    "b3210e95e68187039f11df7d6cd214874a699f06fc33e31ea07cbf6ba69015b1",
  );
  for (const width of widths) {
    const context = await browser.newContext({
      viewport: { width, height: 960 },
      reducedMotion: "reduce",
    });
    const page = await context.newPage();
    page.setDefaultTimeout(6500);
    page.on("pageerror", (err) => problems.push(err.message.slice(0, 500)));
    page.on("response", (res) => {
      if (res.status() >= 400) problems.push(res.status() + " " + res.url());
    });
    for (const [i, route] of routes.entries()) {
      const res = await page.goto(base + route, { waitUntil: "networkidle" });
      assert.equal(res.status(), 200);
      const facts = await page.evaluate(async () => {
        await document.fonts.ready;
        const fragmentLinks = [...document.querySelectorAll('a[href^="#"]')];
        return {
          wide: document.documentElement.scrollWidth,
          heading: document.querySelector("h1")?.textContent,
          missing: fragmentLinks
            .filter(
              (a) =>
                !document.getElementById(decodeURIComponent(a.hash.slice(1))),
            )
            .map((a) => a.hash),
          art: document.querySelector("meta[property='og:image']")?.content,
          canonical: document.querySelector("link[rel=canonical]")?.href,
        };
      });
      if (
        !facts.heading ||
        facts.wide > width ||
        facts.missing.length ||
        !facts.art?.startsWith("https://") ||
        !facts.canonical?.endsWith(route)
      )
        problems.push({ route, width, ...facts });
      if (dump)
        await page.screenshot({ path: dump + "/" + i + "-" + width + ".png" });
      if (width === widths[0] || width === 375) {
        const audit = await new AxeBuilder({ page })
          .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
          .analyze();
        if (audit.violations.length)
          problems.push({
            route,
            width,
            axe: audit.violations.map((v) => [
              v.id,
              v.nodes.length,
              v.nodes[0].target,
              v.nodes[0].failureSummary?.slice(0, 220),
            ]),
          });
      }

      if (i === 0) {
        const slider = page.getByRole("slider");
        await slider.press("Home");
        await page.getByText("50.0%", { exact: true }).waitFor();
        await page.getByRole("button", { name: "Reset distance" }).click();
        assert.equal(await slider.inputValue(), "28");
        if (width <= 930) {
          await page.getByRole("button", { name: "Open menu" }).click();
          await page
            .getByRole("link", { name: "Paper", exact: true })
            .waitFor();
          await page.keyboard.press("Escape");
          assert.equal(
            await page
              .getByRole("button", { name: "Open menu" })
              .getAttribute("aria-expanded"),
            "false",
          );
        }
      } else if (i === 1) {
        assert.equal(await page.locator("#article-text .katex").count(), 437);
        assert.equal(await page.locator("#sec-shared-label").count(), 1);
        assert.equal(await page.locator("#article-text table").count(), 4);
        assert.equal(await page.locator("#article-text img").count(), 2);
      } else if (i === 3) {
        await page.getByRole("checkbox").first().uncheck();
        await page.getByText("226 forecasts", { exact: true }).waitFor();
        await page.getByRole("button", { name: "Reset", exact: true }).click();
        await page.getByText("25 bp", { exact: true }).click();
        await page.getByText("At 25 bp", { exact: false }).first().waitFor();
        await page
          .getByRole("button", { name: /Shared ridge/i })
          .first()
          .click();
        await page.getByText("Gross return", { exact: true }).first().waitFor();
      } else if (i === 4) {
        await page.getByRole("searchbox").fill("increment_bounds");
        await page.getByText("1 theorem", { exact: true }).waitFor();
        await page.getByRole("button", { name: "Clear search" }).click();
        await page.getByText("20 theorems", { exact: true }).waitFor();
      }
      console.log(width, route, facts.wide);
    }
    await context.close();
  }
} finally {
  await browser.close();
  if (problems.length) console.error(JSON.stringify(problems, null, 2));
}
assert.equal(problems.length, 0);
console.log(
  "Verified responsive pages, interactive figures, filters, table, paper and PDF.",
);
