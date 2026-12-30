import {
  readFileSync as read,
  writeFileSync as write,
  copyFileSync as copy,
  mkdirSync as mkdir,
} from "node:fs";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { parse } from "csv-parse/sync";
import { JSDOM } from "jsdom";
import DOMPurify from "dompurify";
import katex from "katex";

for (const d of ["generated", "public/images", "public/pdf"])
  mkdir(d, { recursive: true });
const text = (path) => read(path, "utf8");
const json = (name, obj) =>
  write("generated/" + name + ".json", JSON.stringify(obj, null, 2) + "\n");
const rows = (name, index) =>
  parse(text("../benchmarks/" + name + ".csv"), {
    columns: (header) => [index, ...header.slice(1)],
    cast: (v, ctx) => {
      if (ctx.header || ctx.column === "model") return v;
      if (!v) return null;
      if (!Number.isFinite(Number(v)))
        throw Error("Expected numeric value in " + name);
      return Number(v);
    },
    skip_empty_lines: true,
  });
const results = {
  metrics: rows("metrics", "model"),
  sensitivity: rows("sensitivity", "fee"),
  folds: rows("folds", "index"),
};
for (const name of ["diagnostics", "posthoc", "placement"])
  results[name] = JSON.parse(text("../benchmarks/" + name + ".json"));
const total = results.folds.reduce((v, d) => v + d.n, 0);
if (!total || results.metrics.some((m) => m.n !== total))
  throw Error("Inconsistent decision counts");
json("results", results);

const pdf = read("../paper/main.pdf");
const digest = createHash("sha256").update(pdf).digest("hex");
if (
  digest !== "b3210e95e68187039f11df7d6cd214874a699f06fc33e31ea07cbf6ba69015b1"
)
  throw Error(
    "PDF changed from the alphaXiv release. Check the publication version before updating the site.",
  );
write("public/pdf/geometric-tensor-economics.pdf", pdf);
const abstract = text("../paper/main.tex")
  .split("\\begin{abstract}")[1]
  .split("\\end{abstract}")[0]
  .trim()
  .replaceAll("$", "");
json("papers", [
  {
    slug: "geometric-tensor-economics",
    title:
      "Geometric Tensor Economics: An Information-Geometric Framework for Market Price Discovery",
    author: "Matthew Long",
    abstract,
    pages: 21,
    sha256: digest,
    category: "Statistical finance",
  },
]);

const cleaner = DOMPurify(new JSDOM("").window);
const blog = text("../docs/gte-price-discovery.md").trim().split("\n\n");
const title = blog.shift().replace(/^# /, "");
const by = blog.shift().replaceAll("*", "");
const md = blog
  .join("\n\n")
  .replaceAll("](forecast-windows.png)", "](/images/forecast-windows.png)");
const html = execFileSync(
  "pandoc",
  ["-f", "gfm", "-t", "html5", "--wrap=none"],
  { input: md, encoding: "utf8" },
);
// This essay is prose with no formulas. Fail closed on math until the
// essay has a math renderer and corresponding presentation checks.
const essay = cleaner.sanitize(html, { RETURN_DOM: true });
if (essay.querySelector(".math") || /\\|\$/.test(essay.textContent))
  throw Error("Unexpected math in essay");
json("blog", { title, by, html: essay.innerHTML });
copy("../docs/forecast-windows.png", "public/images/forecast-windows.png");

const descriptions = new Map();
for (const match of text("../lean/README.md").matchAll(
  /^\| .(\w+). \| (.+) \|$/gm,
))
  descriptions.set(match[1], match[2]);
descriptions.set(
  "rotation_cost_sum",
  "The two marginal costs from rotating the target add to the distance along the fixed edge.",
);
descriptions.set(
  "rotation_linear",
  "A nonnegative response on nonnegative costs, zero at zero and satisfying the segment addition law, is linear on that domain.",
);
descriptions.set(
  "rotation_sum",
  "Under linear log odds, the sum of the two rotated responses depends only on the fixed distance.",
);
const proofs = [];
for (const file of ["GTE.lean", "Rotation.lean"]) {
  const src = text("../lean/" + file).split("\n");
  src.forEach((line, i) => {
    const name = line.match(/^theorem (\w+)/)?.[1];
    if (!name) return;
    const summary = descriptions.get(name);
    if (!summary) throw Error("Missing summary for " + name);
    const clean = cleaner.sanitize(
      summary.replace(/\x60([^\x60]+)\x60/g, "<code>$1</code>"),
    );
    proofs.push({
      name,
      file,
      line: i + 1,
      html: clean.replace(/\$([^$]+)\$/g, (_, tex) =>
        katex.renderToString(
          tex
            .replaceAll("&lt;", "<")
            .replaceAll("&gt;", ">")
            .replaceAll("α", "\\alpha ")
            .replaceAll("ε", "\\varepsilon "),
          { throwOnError: true },
        ),
      ),
    });
  });
}
json("proofs", proofs);
console.log(
  total +
    " eligible forecasts, " +
    proofs.length +
    " Lean theorems, archived PDF " +
    digest,
);
