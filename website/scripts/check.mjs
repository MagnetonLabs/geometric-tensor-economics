import assert from "node:assert/strict";
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { chromium } from "playwright";
import { AxeBuilder } from "@axe-core/playwright";
const base = process.env.CHECK_URL || "http://127.0.0.1:8794";
const dump = process.env.SCREENSHOTS;
const readJson = (path) =>
  JSON.parse(readFileSync(new URL(path, import.meta.url), "utf8"));
const proofs = readJson("../generated/proofs.json");
const { sources } = readJson("../../config/information-sources.json");
const coinbaseTrades = sources.filter(
  (row) => row.lineage === "coinbase.btcusd.trade",
);

// A React render can finish after fill() or click(). Wait for the expected
// identities, since a correct row count alone can mask incorrect filters.
function waitForSources(page, expected) {
  return page.waitForFunction(
    (ids) => {
      const actual = Array.from(
        document.querySelectorAll("details summary code"),
        (node) => node.textContent,
      ).sort();
      return (
        actual.length === ids.length && actual.every((id, i) => id === ids[i])
      );
    },
    expected.map((row) => row.id).sort(),
  );
}
if (dump) mkdirSync(dump, { recursive: true });
const routes = [
  "/",
  "/papers/geometric-tensor-economics/",
  "/blog/bitcoin-price-discovery/",
  "/experiments/",
  "/proofs/",
  "/engine/",
  "/sources/",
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
        await page
          .getByText(proofs.length + " theorems", { exact: true })
          .waitFor();
        const ids = await page
          .locator("main li[id]")
          .evaluateAll((rows) => rows.map((row) => "GTE." + row.id));
        assert.equal(new Set(ids).size, ids.length);
        assert.deepEqual(ids.sort(), proofs.map((row) => row.id).sort());
        const topics = page.getByRole("combobox", { name: "Filter by topic" });
        for (const topic of new Set(proofs.map((p) => p.topic))) {
          const group = proofs.filter((row) => row.topic === topic);
          await topics.selectOption({ label: topic });
          await page
            .getByRole("heading", { name: topic, exact: true })
            .waitFor();
          await page.waitForFunction(
            (expected) => {
              const actual = [...document.querySelectorAll("main li[id]")]
                .map((row) => "GTE." + row.id)
                .sort();
              return (
                actual.length === expected.length &&
                actual.every((id, i) => id === expected[i])
              );
            },
            group.map((p) => p.id).sort(),
          );
        }
        await topics.selectOption("");
        await page.getByRole("searchbox").fill("increment_bounds");
        await page.getByText("1 theorem", { exact: true }).waitFor();
        await page.getByRole("button", { name: "Clear search" }).click();
        await page
          .getByText(proofs.length + " theorems", { exact: true })
          .waitFor();
        await page.getByRole("searchbox").fill("0<α≤1");
        await page
          .getByRole("heading", { name: "update_tendsto", exact: true })
          .waitFor();
        await page.getByText("1 theorem", { exact: true }).waitFor();
        await page.getByRole("searchbox").fill("\\mapsto");
        await page.getByText("0 theorems", { exact: true }).waitFor();
        await page
          .getByRole("searchbox")
          .fill("GTE.InformationValue.information_without_mean_gain");
        await page.getByText("1 theorem", { exact: true }).waitFor();
      } else if (route === "/sources/") {
        const search = page.getByRole("searchbox");
        await waitForSources(page, sources);
        await page
          .getByRole("button", {
            name: "Only this lineage for Coinbase trades",
          })
          .click();
        await waitForSources(page, coinbaseTrades);
        await page
          .getByRole("button", { name: /Remove lineage filter/ })
          .click();
        await waitForSources(page, sources);
        await search.fill("overlap.coinbase.websocket");
        const single = sources.filter(
          (row) => row.id === "overlap.coinbase.websocket",
        );
        assert.equal(single.length, 1);
        await waitForSources(page, single);
        await page.locator("details summary").first().click();
        await page.getByRole("link", { name: "Provider reference" }).waitFor();
        await page
          .getByRole("button", {
            name: /^Show all \d+ paths for Coinbase trades/,
          })
          .click();
        await waitForSources(page, coinbaseTrades);
        await page.getByRole("button", { name: "Reset filters" }).click();
        await waitForSources(page, sources);
        await page.getByRole("button", { name: /^Proposed/ }).click();
        await waitForSources(
          page,
          sources.filter((r) => r.status === "proposed"),
        );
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
