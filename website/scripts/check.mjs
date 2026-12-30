import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { chromium } from "playwright";
import { AxeBuilder } from "@axe-core/playwright";
const base = process.env.CHECK_URL || "http://127.0.0.1:8794";
const dump = process.env.SCREENSHOTS;
const readJson = (path) =>
  JSON.parse(readFileSync(new URL(path, import.meta.url), "utf8"));
const proofs = readJson("../generated/proofs.json");
const revisionPath = "/pdf/the-value-of-market-information.pdf";
const revision = readJson("../generated/revision.json");
const bundle = JSON.parse(
  execFileSync("python3", ["scripts/information.py"], {
    cwd: new URL("../", import.meta.url),
    maxBuffer: 2 * 1024 * 1024,
    encoding: "utf8",
  }),
);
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
async function checkMeasurement(page, width) {
  await page
    .locator('main a[href$="/blob/main/docs/information-quality.md"]')
    .waitFor();
  assert.equal(
    await page.locator("#measurement").count(),
    Number(Boolean(bundle.quality)),
  );
  if (!bundle.quality) return;
  assert.equal(bundle.synthetic, false);
  const q = bundle.quality;
  const clock = page.getByRole("group", {
    name: "Coinbase observation horizon",
  });
  const deadline = page.getByRole("group", {
    name: "Time since first receipt",
  });
  await page.locator('main a[href="#measurement"]').click();
  await page.locator("#measurement").scrollIntoViewIfNeeded();
  if (dump) {
    await page
      .locator('section[aria-labelledby="measurement-title"]')
      .screenshot({ path: dump + "/quality-" + width + ".png" });
  }
  for (const t of ["1", "30", "5"]) {
    const button = clock.getByRole("button", {
      name: t + " " + (t === "1" ? "second" : "seconds"),
      exact: true,
    });
    await button.click();
    const row = page.locator('[data-horizon-check="' + t + '"]');
    await row.waitFor();
    assert.equal(await button.getAttribute("aria-pressed"), "true");
    for (const [group, v] of Object.entries(q.selection[t])) {
      const actual = row.locator('[data-group="' + group + '"]');
      assert.equal(
        await actual.locator("strong").textContent(),
        v.mean_abs_bp?.toFixed(3) ?? "—",
      );
      assert.ok(
        (await actual.locator("small").textContent()).includes(
          v.n.toLocaleString("en-US") + " paths",
        ),
      );
      if (v.depth_gain_bp2 !== null)
        assert.ok(
          (await actual.locator("small").textContent()).includes(
            (v.depth_gain_bp2 > 0 ? "+" : v.depth_gain_bp2 < 0 ? "−" : "") +
              Math.abs(v.depth_gain_bp2).toFixed(4) +
              " bp²",
          ),
        );
    }
  }
  for (const [i, t] of ["0", "250", "1000", "5000", "30000"].entries()) {
    const button = deadline.getByRole("button").nth(i);
    await button.click();
    const row = page.locator('[data-deadline-check="' + t + '"]');
    await row.waitFor();
    assert.equal(await button.getAttribute("aria-pressed"), "true");
    for (const [key, counts] of Object.entries(q.delivery.cohorts)) {
      const data = counts[t];
      const actual = row.locator('[data-arrival="' + key + '"]');
      assert.equal(
        await actual.locator("strong").textContent(),
        data.eligible
          ? (100 * (data.both / data.eligible)).toFixed(1) + "%"
          : "—",
      );
      assert.ok(
        (await actual.locator("small").textContent()).includes(
          data.both.toLocaleString("en-US") +
            " of " +
            data.eligible.toLocaleString("en-US") +
            " IDs",
        ),
      );
    }
    assert.ok(
      (await page.evaluate(() => document.documentElement.scrollWidth)) <=
        width,
    );
  }
  await deadline.getByRole("button", { name: "1 sec", exact: true }).click();
}
async function checkEndpoints(page, width) {
  const section = page.locator("#missing-quotes");
  assert.equal(await section.count(), Number(!!bundle.quality));
  if (!bundle.quality) return;
  const rows = bundle.quality.endpoints;
  const picker = section.getByRole("combobox", { name: "Forecast comparison" });
  assert.deepEqual(
    (
      await picker
        .locator("option")
        .evaluateAll((els) => els.map((e) => e.value))
    ).sort(),
    Object.keys(rows["5"].comparisons).sort(),
  );
  const fmt = (x) =>
    (x < 0 ? "−" : x > 0 ? "+" : "") +
    (x && Math.abs(x) < 0.000005
      ? Math.abs(x).toExponential(2)
      : Math.abs(x).toFixed(5));
  const clock = section.getByRole("group", { name: "Median endpoint horizon" });
  for (const h of ["1", "30", "5"]) {
    await clock
      .getByRole("button", {
        name: h + (h === "1" ? " second" : " seconds"),
        exact: true,
      })
      .click();
    const row = rows[h];
    const keys =
      width === 1440 || width === 375
        ? Object.keys(row.comparisons)
        : ["data_simple", "interaction", "liquidity", "trees"];
    for (const key of keys) {
      await picker.selectOption(key);
      const selected = section.locator(
        'figure[data-endpoint-comparison="' +
          key +
          '"][data-seconds="' +
          h +
          '"]',
      );
      await selected.waitFor();
      const { common, observed, lower, upper } = row.comparisons[key];
      assert.deepEqual(await selected.locator("strong").allTextContents(), [
        fmt(common),
        fmt(observed),
        fmt(lower) + " to " + fmt(upper),
      ]);
      assert.deepEqual(
        await selected.locator("div small").allTextContents(),
        [row.common, row.observed, row.n].map(
          (n) => n.toLocaleString("en-US") + " forecasts",
        ),
      );
      const reversed = (lower > 0 && common < 0) || (upper < 0 && common > 0);
      assert.equal(
        (await selected.locator("p b").textContent()).includes("sign reverses"),
        reversed,
      );
      assert.ok(
        (await page.evaluate(() => document.documentElement.scrollWidth)) <=
          width,
      );
      if (
        dump &&
        h === "5" &&
        (key === "trees" || key === "liquidity") &&
        (width === 1440 || width === 375)
      ) {
        await section.screenshot({
          path: dump + "/endpoint-" + key + "-" + width + ".png",
        });
      }
    }
  }
  await picker.selectOption("liquidity");
}
async function checkInformation(page, width) {
  const selector = page.getByRole("group", {
    name: "Choose an evaluation period",
  });
  const first = selector.getByRole("button", { name: /Primary evaluation/ });
  const second = selector.getByRole("button", { name: /Later stress test/ });
  assert.equal(await first.getAttribute("aria-pressed"), "true");
  assert.equal(await second.getAttribute("aria-pressed"), "false");
  assert.equal(
    await page.getByText(/Synthetic rehearsal/).count(),
    Number(bundle.synthetic),
  );
  assert.equal(
    await page.getByText(/v2_repeat --design-only/).count(),
    Number(bundle.scheduled_each !== null),
  );
  assert.equal(
    await page.locator("#window-comparison").count(),
    Number(Boolean(bundle.comparison)),
  );
  // Reserved for the five cross-window tests, even when only the
  // development diagnostic is present on this page.
  assert.equal(
    await page.locator("[data-comparison]").count(),
    bundle.comparison ? 5 : 0,
  );
  if (bundle.comparison) {
    const labels = {
      positive: "Repeated positive",
      negative: "Repeated negative",
      reversed: "Reversed",
      unresolved: "Unresolved",
    };
    const group = page.locator('section[aria-labelledby="window-comparison"]');
    const rows = group.locator("[data-comparison]");
    assert.equal(await rows.count(), 5);
    for (const [key, sign] of Object.entries(bundle.comparison.signs)) {
      const row = group.locator('[data-comparison="' + key + '"]');
      assert.equal(
        await row.locator("[data-repeated]").textContent(),
        labels[sign],
      );
      for (const period of ["first", "second"]) {
        const expected = bundle.studies[period].tests["120"][key];
        const result = row.locator('[data-window="' + period + '"]');
        const rounded = (n) =>
          n === null
            ? "—"
            : String(Number(n.toPrecision(5))).replace(/^-/, "−");
        const interval =
          expected.lower === null
            ? "—"
            : "[" +
              rounded(expected.lower) +
              ", " +
              rounded(expected.upper) +
              "]";
        assert.equal(
          await result.locator("strong").textContent(),
          (expected.mean > 0 ? "+" : "") + rounded(expected.mean),
        );
        assert.equal(await result.locator("div").textContent(), interval);
        assert.deepEqual(await result.locator("b").allTextContents(), [
          rounded(expected.family_p),
          rounded(expected.p_holm),
        ]);
      }
    }
  }
  await checkPeriod(page, width, "first");
  await second.press("Space");
  await page.locator('[data-period="second"]').waitFor();
  assert.equal(await second.getAttribute("aria-pressed"), "true");
  assert.equal(await first.getAttribute("aria-pressed"), "false");
  await checkPeriod(page, width, "second");
  await first.click();
  await page.locator('[data-period="first"]').waitFor();
}
async function checkPeriod(page, width, period) {
  const study = bundle.studies[period];
  const aggregate = "/tree/main/benchmarks/v2/" + period + "/";
  assert.equal(
    await page.locator('main a[href$="' + aggregate + '"]').count(),
    Number(Boolean(study)),
  );
  assert.equal(
    await page
      .locator('[data-run="' + period + '"]')
      .getByText("Awaiting report")
      .count(),
    Number(!study),
  );
  const button = (name) => page.getByRole("button", { name });
  const active = page.locator('[data-cell][data-active="true"]');
  const verifyCells = async (effect, letters) => {
    await page.locator('[data-effect="' + effect + '"]').waitFor();
    assert.equal(
      await active.evaluateAll((nodes) =>
        nodes.map((n) => n.dataset.cell).join(""),
      ),
      letters,
    );
  };
  await verifyCells("data_simple", "AC");
  await button(/^Add market data to G/).click();
  await verifyCells("data_advanced", "BD");
  await button(/^Add G \+ T to prices/).click();
  await verifyCells("representation_prices", "AB");
  await button(/^Add G \+ T to all/).click();
  await verifyCells("representation_rich", "CD");
  await button(/^Measure the interaction/).click();
  await verifyCells("interaction", "ABCD");
  const scores = page.locator("[data-cell] strong");
  if (!study) {
    await page.getByText(/Awaiting the final report/).waitFor();
    assert.equal(await scores.count(), 0);
    assert.equal(
      await page.locator("#decisions, #paired, [data-model]").count(),
      0,
    );
    return;
  }
  const expectPrimary = async () => {
    const flags = study.gating;
    assert.deepEqual(
      await page.locator("#decisions ~ div b").allTextContents(),
      [
        flags.original_gate,
        flags.jointly_supported_representation,
        flags.tensor_increment,
        flags.across_learner_families,
      ].map((pass) => (pass ? "Met" : "Unmet")),
    );
  };
  for (const suffix of [
    "/blob/main/docs/information-quality.md",
    aggregate,
    ...(revision.href ? [revision.href] : []),
  ])
    await page
      .locator('main a[href$="' + suffix + '"]')
      .first()
      .waitFor();
  await page.getByText(study.report_sha256, { exact: false }).waitFor();
  if (period === "second")
    await page.getByText(/These descriptive checks/).waitFor();
  const expectedScores = async (target, horizon) => {
    const table = study.scores[target][horizon];
    const actual = await scores.allTextContents();
    assert.deepEqual(
      actual,
      ["A", "B", "C", "D"].map((key) => {
        const mse = table[key].mse_bp2;
        return mse === null ? "—" : String(Number(mse.toPrecision(5)));
      }),
    );
    assert.equal(await page.locator("[data-model]").count(), 13);
  };
  await expectedScores("consensus", "5");
  await expectPrimary();
  await button(/^300 s$/).click();
  await page.getByText(/Sensitivity only · 300/).waitFor();
  await expectPrimary();
  await button(/^Coinbase$/).click();
  await page.getByText(/Coinbase tracks/).waitFor();
  await expectedScores("coinbase", "5");
  assert.equal(await page.locator("#decisions, #paired").count(), 0);
  await button(/^30 s$/).click();
  await page.getByText("Scored at 30 s", { exact: false }).waitFor();
  await expectedScores("coinbase", "30");
  await button(/^1 s$/).click();
  await page.getByText("Scored at 1 s", { exact: false }).waitFor();
  await expectedScores("coinbase", "1");
  await button(/^Consensus$/).click();
  await page.locator("#paired").waitFor();
  await expectedScores("consensus", "1");
  await button(/^30 s$/).click();
  await page.getByText("Scored at 30 s", { exact: false }).waitFor();
  await expectedScores("consensus", "30");
  assert.equal(await page.locator("#decisions").count(), 0);
  await button(/^5 s$/).click();
  await page.locator("#decisions").waitFor();
  await button(/^120 s$/).click();
  await page.getByText(/Primary block length · 120/).waitFor();
  for (const item of await page.locator("main details summary").all())
    if (!(await item.evaluate((e) => e.parentElement.open))) await item.click();
  assert.ok(
    (await page.evaluate(() => document.documentElement.scrollWidth)) <= width,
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
  "/information/",
];
const widths = (process.env.WIDTHS || "1440,375,390,430,768,1024,1060")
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
  const hasRevision = existsSync(
    new URL("../../paper/v2/publication.json", import.meta.url),
  );
  const published = await fetch(base + revisionPath);
  if (hasRevision) {
    assert.ok(!bundle.synthetic && bundle.comparison);
    const record = JSON.parse(
      execFileSync("python3", ["-m", "experiments.paper_release", "--check"], {
        cwd: new URL("../../", import.meta.url),
        encoding: "utf8",
      }),
    );
    assert.deepEqual(revision, {
      href: revisionPath,
      sha256: record.pdf_sha256,
    });
    assert.equal(published.status, 200);
    assert.equal(
      createHash("sha256")
        .update(Buffer.from(await published.arrayBuffer()))
        .digest("hex"),
      record.pdf_sha256,
    );
  } else {
    assert.deepEqual(revision, { href: null, sha256: null });
    assert.equal(published.status, 404);
  }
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

      if (route === "/" || route === "/information/") {
        const links = page.locator('main a[href="' + revisionPath + '"]');
        assert.equal((await links.count()) > 0, hasRevision);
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
          await page
            .getByRole("link", { name: "Information", exact: true })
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
        await page.getByRole("searchbox").fill("GTE.Support.leader_limit");
        await page
          .getByRole("heading", { name: "leader_limit", exact: true })
          .waitFor();
        await page.getByText("1 theorem", { exact: true }).waitFor();
        await page
          .getByRole("searchbox")
          .fill("GTE.MedianBounds.aggregate_width");
        await page
          .getByRole("heading", { name: "aggregate_width", exact: true })
          .waitFor();
        await page.getByText("1 theorem", { exact: true }).waitFor();
        await page.getByRole("searchbox").fill("log(9)/3");
        await page
          .getByRole("heading", { name: "leader_limit", exact: true })
          .waitFor();
      } else if (route === "/information/") {
        await checkMeasurement(page, width);
        await checkEndpoints(page, width);
        await checkInformation(page, width);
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
