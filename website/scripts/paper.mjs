// Convert the repository's published LaTeX into a reader fragment, without
// depending on a working-tree .aux/.bbl, a TeX installation or remote assets.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import createDOMPurify from "dompurify";
import { JSDOM } from "jsdom";
import katex from "katex";

const website = fileURLToPath(new URL("../", import.meta.url));
const paper = join(website, "../paper");
const images = join(website, "public/images/paper");
const generated = join(website, "generated");
mkdirSync(images, { recursive: true });
mkdirSync(generated, { recursive: true });

function pandoc(from, to, input, args = []) {
  return execFileSync("pandoc", ["--sandbox", "-f", from, "-t", to, ...args], {
    cwd: paper,
    input,
    encoding: "utf8",
    maxBuffer: 8 * 1024 * 1024,
  });
}
const read = (name) => readFileSync(join(paper, name), "utf8");
const source = read("main.tex")
  .replace(/\\input\{(sections\/[a-z-]+)\}/g, (_, path) => read(path + ".tex"))
  // Pandoc otherwise places the abstract in standalone document metadata.
  .replace("\\begin{abstract}", "\\section{Abstract}")
  .replace("\\end{abstract}", "");
// Use Pandoc's math delimiters only. The unified option is new in Pandoc 3.
const mathOption = execFileSync("pandoc", ["--help"], {
  encoding: "utf8",
}).includes("--math-method=")
  ? "--math-method=mathjax"
  : "--mathjax";
const html = pandoc("latex", "html5", source, [
  mathOption,
  "--shift-heading-level-by=1",
  "--wrap=none",
  "--quiet",
]);
const { window } = new JSDOM();
const body = createDOMPurify(window).sanitize(html, {
  RETURN_DOM: true,
  USE_PROFILES: { html: true },
  FORBID_ATTR: ["style"],
});
const all = (selector) => [...body.querySelectorAll(selector)];
function element(tag, value = "") {
  const node = body.ownerDocument.createElement(tag);
  node.textContent = value;
  return node;
}

// Pandoc numbers theorem environments consecutively, whereas the paper
// restarts their shared counter in each section. Rebuild references together.
const labels = new Map();
const slug = (label) => label.replaceAll(":", "-");
function mark(node, number) {
  if (!node.id) return;
  assert(!labels.has(node.id), "Duplicate reference: " + node.id);
  labels.set(node.id, number);
  node.id = slug(node.id);
}
// Count source headings rather than attempting to parse formatted TeX titles.
const parts = source.split(/\\appendix\b/);
assert.equal(parts.length, 2, "Expected a single appendix declaration");
const regularHeadings = (parts[0].match(/\\section\{/g)?.length || 0) - 1; // synthetic abstract
const appendixHeadings = parts[1].match(/\\section\{/g)?.length || 0;
assert(appendixHeadings > 0 && appendixHeadings <= 26);
let headingIndex = 0;
let section = 0,
  subsection = 0,
  theorem = 0;
for (const node of all(
  "h2,h3,.lemma,.proposition,.theorem,.corollary,.definition,.remark",
)) {
  if (node.id === "abstract") continue;
  if (node.localName === "h2") {
    headingIndex++;
    section =
      headingIndex <= regularHeadings
        ? headingIndex
        : String.fromCharCode(64 + headingIndex - regularHeadings);
    subsection = theorem = 0;
    mark(node, section);
    node.dataset.number = section;
  } else if (node.localName === "h3") {
    const number = section + "." + ++subsection;
    mark(node, number);
    node.dataset.number = number;
  } else {
    const number = section + "." + ++theorem;
    const title = node.querySelector(
      ":scope > p:first-child > :is(strong,em):first-child",
    );
    assert(
      title && /^[A-Za-z]+\s+[\d.]+$/.test(title.textContent),
      "Missing theorem heading",
    );
    title.textContent = title.textContent.replace(/[\d.]+$/, number);
    mark(node, number);
  }
}

assert.equal(headingIndex, regularHeadings + appendixHeadings);

// Math is typeset once at build time, with no trusted commands or browser
// runtime. Keep semantic MathML while removing its duplicate TeX annotation.
let equations = 0;
for (const node of all("span.math")) {
  const displayMode = node.classList.contains("display");
  const delimited = node.textContent.trim();
  assert(
    displayMode
      ? /^\\\[[\s\S]+\\\]$/.test(delimited)
      : /^\\\([\s\S]+\\\)$/.test(delimited),
  );
  let tex = delimited.slice(2, -2).trim();
  const label = tex.match(/\\label\{([^}]+)\}/);
  if (label) {
    node.id = label[1];
    mark(node, ++equations);
    tex = tex
      .replace(label[0], "")
      .replace(/\\(?:begin|end)\{equation\}/g, "")
      .trim();
  }
  node.innerHTML = katex.renderToString(tex, {
    displayMode,
    throwOnError: true,
    trust: false,
    strict: "error",
  });
  node.querySelector("annotation")?.remove();
  if (label) {
    node.classList.add("numbered");
    const number = element("span", "(" + equations + ")");
    number.className = "equation-number";
    node.append(number);
  }
}

for (const [i, table] of all("table").entries()) {
  mark(table, i + 1);
  const name = "Table " + (i + 1);
  table.caption.prepend(element("strong", name + ". "));
  table.querySelectorAll("thead th").forEach((cell) => (cell.scope = "col"));
  const wrap = element("div");
  wrap.className = "table-scroll";
  wrap.tabIndex = 0;
  wrap.setAttribute("role", "region");
  wrap.setAttribute("aria-label", name);
  table.replaceWith(wrap);
  wrap.append(table);
}

// Pandoc drops the TikZ picture. Reproduce its labeled square and forced
// midpoint diagram in SVG so that the labels remain sharp on large screens.
const figureFiles = {
  "fig:cycle": [
    "cycle.svg",
    700,
    275,
    "A square with dashed diagonals. On the line between venues 1 and 3, both 2 and 4 would have to occupy the same midpoint.",
  ],
  "fig:path": [
    "pilot.png",
    1440,
    1140,
    "Copy cost, cumulative loss difference and simulated net profit across the hourly pilot. A gap interrupts the series and the shared and pair profit curves nearly coincide.",
  ],
};
writeFileSync(
  join(images, "cycle.svg"),
  readFileSync(join(website, "scripts/paper-cycle.svg")),
);
execFileSync("pdftoppm", [
  "-singlefile",
  "-r",
  "200",
  "-png",
  join(paper, "figures/pilot.pdf"),
  join(images, "pilot"),
]);
for (const [i, figure] of all("figure").entries()) {
  const [file, width, height, alt] = figureFiles[figure.id];
  mark(figure, i + 1);
  const img = element("img");
  img.src = "/images/paper/" + file;
  img.width = width;
  img.height = height;
  img.alt = alt;
  img.loading = "lazy";
  const caption = figure.querySelector("figcaption");
  caption.prepend(element("strong", "Figure " + (i + 1) + ". "));
  figure.replaceChildren(img, caption);
}

const crossReferences = all("a[data-reference]");
assert.equal(
  crossReferences.length,
  source.match(/\\(?:eq)?ref\{/g)?.length ?? 0,
  "Missing cross-references",
);
for (const link of crossReferences) {
  const id = link.dataset.reference;
  assert(labels.has(id), "Missing cross-reference: " + id);
  const number = String(labels.get(id));
  link.textContent =
    link.dataset.referenceType === "eqref" ? "(" + number + ")" : number;
  link.href = "#" + slug(id);
  link.removeAttribute("data-reference");
  link.removeAttribute("data-reference-type");
}

// Preserve plainnat's numeric order, full page ranges and bibliographic notes.
const citations = all(".citation");
const keys = new Set(citations.map((c) => c.dataset.cites));
const authors = new Intl.ListFormat("en", { type: "conjunction" });
// This sequence comes from the pinned PDF build's plainnat bibcite records.
const order = JSON.parse(
  readFileSync(new URL("./bibliography-order.json", import.meta.url), "utf8"),
);
const entries = JSON.parse(
  pandoc(
    "bibtex",
    "csljson",
    read("theory.bib") + "\n" + read("references.bib"),
  ),
)
  .filter((entry) => keys.has(entry.id))
  .sort((a, b) => order.indexOf(a.id) - order.indexOf(b.id));
assert.deepEqual(
  entries.map((e) => e.id),
  order,
  "Citation keys differ from the PDF build",
);
const heading = element("h2", "References");
heading.id = "references";
const list = element("ol");
list.className = "references";
body.append(heading, list);
function plain(value) {
  const template = body.ownerDocument.createElement("template");
  template.innerHTML = createDOMPurify(window).sanitize(value, {
    ALLOWED_TAGS: [],
    ALLOWED_ATTR: [],
  });
  return template.content.textContent;
}
for (const entry of entries) {
  const item = element("li");
  item.id = "ref-" + entry.id;
  const names = entry.author.map(
    (a) => a.literal || [a.given, a.family].filter(Boolean).join(" "),
  );
  item.append(authors.format(names) + ". ");
  const title = plain(entry.title);
  item.append(entry.type === "book" ? element("em", title) : title);
  if (entry["container-title"]) {
    assert(
      entry.volume && entry.page,
      "Missing journal volume or pages for " + entry.id,
    );
    const issue = entry.issue ? "(" + entry.issue + ")" : "";
    item.append(
      ". ",
      element("em", plain(entry["container-title"])),
      ", " + entry.volume + issue + ":" + entry.page.replaceAll("-", "–"),
    );
  } else if (entry.publisher) {
    item.append(". " + entry.publisher);
  }
  item.append(", " + entry.issued["date-parts"][0][0] + ". ");
  const anchor = element("a", entry.DOI ? "doi " + entry.DOI : entry.URL);
  const url = new URL(entry.DOI ? "https://doi.org/" + entry.DOI : entry.URL);
  assert.equal(url.protocol, "https:");
  anchor.href = url.href;
  item.append(anchor, ".");
  if (entry.note) item.append(" " + plain(entry.note) + ".");
  list.append(item);
}
for (const citation of citations) {
  const index = entries.findIndex((e) => e.id === citation.dataset.cites);
  assert(index !== -1, "Unresolved citation: " + citation.dataset.cites);
  const link = element("a", "[" + (index + 1) + "]");
  link.href = "#ref-" + entries[index].id;
  link.setAttribute("role", "doc-biblioref");
  citation.replaceChildren(link);
}

for (const h of all("h2,h3")) {
  const copy = h.cloneNode(true);
  for (const n of copy.querySelectorAll(".katex-mathml")) n.remove();
  h.dataset.label = copy.textContent.trim();
  assert(
    h.dataset.label && !/\\|\[@/.test(h.dataset.label),
    "Invalid heading label",
  );
  assert(
    !h.querySelector("a"),
    "Heading permalink cannot contain a nested link",
  );
}
const ids = new Set(all("[id]").map((node) => node.id));
assert.equal(ids.size, all("[id]").length);
for (const link of all("a[href^='#']")) {
  assert(ids.has(link.hash.slice(1)), "Unresolved anchor: " + link.hash);
}
for (const kind of [
  "section",
  "subsection",
  "proof",
  "theorem",
  "proposition",
  "lemma",
  "definition",
  "remark",
  "corollary",
  "figure",
  "table",
  "equation",
]) {
  const isHeading = kind === "section" || kind === "subsection";
  const pattern = isHeading ? "\\" + kind + "{" : "\\begin{" + kind + "}";
  const selector =
    {
      section: "h2:not(#references)",
      subsection: "h3",
      equation: ".numbered",
      table: "table",
      figure: "figure",
    }[kind] || "." + kind;
  assert.equal(
    all(selector).length,
    source.split(pattern).length - 1,
    "Conversion lost a " + kind,
  );
}
assert.equal(entries.length, keys.size);
assert.equal(citations.length, source.split("\\cite{").length - 1);
assert(!body.textContent.includes("\\"), "Unrendered LaTeX found");
writeFileSync(join(generated, "paper.html"), body.innerHTML + "\n");
console.log(
  "Paper:",
  all("h2").length,
  "headings,",
  all(".katex").length,
  "expressions,",
  entries.length,
  "references",
);
window.close();
