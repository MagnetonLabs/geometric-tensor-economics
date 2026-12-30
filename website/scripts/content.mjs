import {
  readFileSync as read,
  writeFileSync as write,
  copyFileSync as copy,
  mkdirSync as mkdir,
  lstatSync,
  rmSync,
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

// A private draft and an artificial rehearsal must stay out of the export.
// Only a separate publication record for two checked market reports opts in.
const revisionPath = "/pdf/the-value-of-market-information.pdf";
rmSync("public" + revisionPath, { force: true });
let revision = { href: null, sha256: null };
if (lstatSync("../paper/v2/publication.json", { throwIfNoEntry: false })) {
  const record = JSON.parse(
    execFileSync("python3", ["-m", "experiments.paper_release", "--check"], {
      cwd: "..",
      encoding: "utf8",
    }),
  );
  const buffer = read("../paper/v2/main.pdf");
  const hash = createHash("sha256").update(buffer).digest("hex");
  if (hash !== record.pdf_sha256)
    throw Error("The working paper changed during the build.");
  write("public" + revisionPath, buffer, { flag: "wx" });
  revision = { href: revisionPath, sha256: hash };
}
json("revision", revision);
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

// The guides use text, inline code and inline math. Split first, so a
// comparison such as $x<y$ never reaches the HTML parser as a start tag.
const doc = new JSDOM("").window.document;
function decode(value) {
  const text = doc.createElement("textarea");
  text.innerHTML = value.replaceAll("<", "&lt;");
  return text.textContent;
}
function renderSummary(raw) {
  const output = doc.createElement("div");
  let terms = "";
  for (const part of raw.split(/(\$[^$]+\$|\x60[^\x60]+\x60)/g)) {
    if (part.startsWith("$") && part.endsWith("$") && part.length > 2) {
      const tex = decode(part.slice(1, -1))
        .replaceAll("α", "\\alpha ")
        .replaceAll("ε", "\\varepsilon ");
      const math = doc.createElement("span");
      math.innerHTML = katex.renderToString(tex, {
        throwOnError: true,
        trust: false,
      });
      // Index one presentation tree. KaTeX also emits a visual copy and
      // a TeX annotation, both of which would give spurious search hits.
      const presentation = math.querySelector(
        ".katex-mathml semantics > :first-child",
      );
      if (!presentation) throw Error("Missing math presentation for " + tex);
      // MathML inserts an invisible function-application separator.
      terms += presentation.textContent.replaceAll("\u2061", "");
      output.append(...math.childNodes);
    } else if (
      part.startsWith("\x60") &&
      part.endsWith("\x60") &&
      part.length > 2
    ) {
      const code = doc.createElement("code");
      code.textContent = part.slice(1, -1);
      output.append(code);
      terms += code.textContent;
    } else {
      if (/[$\x60]/.test(part)) throw Error("Malformed proof summary: " + raw);
      const prose = decode(part);
      output.append(prose);
      terms += prose;
    }
  }
  return { html: output.innerHTML, terms };
}

const rotation = [
  [
    "rotation_cost_sum",
    "The two marginal costs from rotating the target add to the distance along the fixed edge.",
  ],
  [
    "rotation_linear",
    "A nonnegative response on nonnegative costs, zero at zero and satisfying the segment addition law, is linear on that domain.",
  ],
  [
    "rotation_sum",
    "Under linear log odds, the sum of the two rotated responses depends only on the fixed distance.",
  ],
];

// Sections identify topics. The order of declarations in Lean has no bearing
// on their classification. Only theorem sections supply descriptions.
const modules = [
  {
    name: "GTE",
    namespace: "GTE",
    guide: "README.md",
    topics: new Map([
      ["Finite graph costs", "Finite graph costs"],
      ["Three-site extension", "Three-site extension"],
      ["Quadratic price", "Quadratic price"],
    ]),
  },
  {
    name: "Rotation",
    namespace: "GTE",
    topics: new Map([["Target rotation", "Target rotation"]]),
  },
  {
    name: "Directed",
    namespace: "GTE.Directed",
    guide: "V2.md",
    topics: new Map([["Checked statements", "Directed information"]]),
  },
  {
    name: "InformationValue",
    namespace: "GTE.InformationValue",
    guide: "InformationValue.md",
    topics: new Map([["Index of checked statements", "Value of information"]]),
  },
  {
    name: "Support",
    namespace: "GTE.Support",
    guide: "Support.md",
    topics: new Map([["Audited declarations", "Support and smoothing"]]),
  },
  {
    name: "MedianBounds",
    namespace: "GTE.MedianBounds",
    guide: "MedianBounds.md",
    topics: new Map([["Audited declarations", "Missing quotes"]]),
  },
];

function descriptions(module) {
  const summaries = new Map();
  function add(name, summary, topic) {
    const id = module.namespace + "." + name;
    if (summaries.has(id)) throw Error("Duplicate summary for " + id);
    summaries.set(id, { summary, topic });
  }
  if (module.guide) {
    let topic;
    for (const line of text("../lean/" + module.guide).split(/\r?\n/)) {
      if (line.startsWith("## "))
        topic = module.topics.get(line.slice(3).trim());
      const entry = line.match(/^\| \x60(\w+)\x60 \| (.+) \|$/);
      if (topic && entry) add(entry[1], entry[2], topic);
    }
  } else {
    for (const [name, summary] of rotation)
      add(name, summary, "Target rotation");
  }
  for (const title of module.topics.values()) {
    if (![...summaries.values()].some((row) => row.topic === title))
      throw Error("Missing proof section for " + title);
  }
  return summaries;
}

const proofs = [];
const ids = new Set();
for (const module of modules) {
  const file = module.name + ".lean";
  const src = text("../lean/" + file).split(/\r?\n/);
  const prefix = file === "GTE.lean" ? "" : module.name;
  const audit = new Set();
  for (const [, id] of text("../lean/" + prefix + "Audit.lean").matchAll(
    /^#print axioms (\S+)$/gm,
  )) {
    if (audit.has(id)) throw Error("Duplicate audit entry for " + id);
    audit.add(id);
  }
  const summaries = descriptions(module);
  src.forEach((line, i) => {
    const decl = line.match(/^\s*theorem\s+(\S+)/);
    if (!decl) return;
    const name = decl[1];
    const id = module.namespace + "." + name;
    if (!audit.delete(id)) throw Error("Missing audit entry for " + id);
    if (ids.has(id)) throw Error("Duplicate declaration for " + id);
    ids.add(id);
    const entry = summaries.get(id);
    if (!entry) throw Error("Missing summary for " + id);
    summaries.delete(id);
    proofs.push({
      id,
      name,
      file,
      line: i + 1,
      topic: entry.topic,
      ...renderSummary(entry.summary),
    });
  });
  if (audit.size) throw Error("Unexpected audit entries in " + file);
  if (summaries.size) throw Error("Unexpected summaries for " + file);
}
json("proofs", proofs);
console.log(
  total +
    " eligible forecasts, " +
    proofs.length +
    " Lean theorems, archived PDF " +
    digest,
);
