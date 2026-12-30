import parse from "html-react-parser";
import { ArrowRight, ArrowUpRight } from "lucide-react";
import "katex/dist/katex.min.css";
import ProofExplorer from "../../components/ProofExplorer";
import s from "../../components/ProofExplorer.module.css";
import proofs from "../../generated/proofs.json";
import { meta, paperUrl, repo } from "../../lib/site";

export const metadata = meta(
  "Lean proofs · Geometric Tensor Economics",
  "Search Lean 4 theorems on network costs, dealer prices, directed information and the value of predictive signals. Inspect assumptions and proofs.",
  "/proofs/",
  "proofs",
);

const topics = [
  {
    title: "Finite graph costs",
    description:
      "Each edge carries a load. The network cost sums each load times the distance it travels.",
  },
  {
    title: "Three-site extension",
    description:
      "The shared price starts at half the triangle’s perimeter. These results bound the cost of reaching the third site.",
  },
  {
    title: "Quadratic price",
    description:
      "Total weight must be positive. The interval and stability bounds also require nonnegative individual weights. The updates use a fixed target.",
  },
  {
    title: "Target rotation",
    description:
      "Keep one edge fixed and vary which venue receives the report. A segment addition law restricts how log odds can respond to cost.",
  },
  {
    title: "Directed information",
    description:
      "Compare positive conditional laws on a finite set. The proofs cover model error, limits on geometric interpretations and the cost of a matched trade.",
  },
  {
    title: "Value of information",
    description:
      "Group detailed observations into summaries. Learn when the summary preserves the distribution of future moves and when it preserves only the conditional mean.",
  },
  {
    title: "Support and smoothing",
    description:
      "An impossible neutral state can create an apparent interaction between two sources. The proofs show why that effect persists as a fixed table is repeated and when smoothing alone can raise a log score.",
  },
  {
    title: "Missing quotes",
    description:
      "If one of three quotes disappears, the other two bound the median. Compare two fixed forecasts across every value the missing quote could take.",
  },
].map((topic) => ({
  ...topic,
  rows: proofs.filter((p) => p.topic === topic.title),
}));

const grouped = topics.flatMap((topic) => topic.rows.map((row) => row.id));
if (
  topics.some((topic) => !topic.rows.length) ||
  grouped.length !== proofs.length ||
  new Set(grouped).size !== proofs.length
) {
  throw Error("Each Lean result must appear in exactly one proof topic.");
}

const source = repo + "/blob/main/lean/";

export default function Proofs() {
  const groups = topics.map((topic) => ({
    ...topic,
    rows: topic.rows.map(({ id, name, file, line, html, terms }) => ({
      id,
      name,
      file,
      line,
      href: source + file + "#L" + line,
      summary: parse(html),
      terms,
    })),
  }));
  return (
    <div className={"wrap " + s.page}>
      <header className={s.head}>
        <div className={s.eyebrow}>Lean 4 · Mathlib</div>
        <h1>Formal proofs</h1>
        <p>
          Explore {proofs.length} machine-checked theorems. Each entry links to
          the original Lean statement and its proof.
        </p>
        <nav aria-label="Proof resources">
          <a href={repo + "/tree/main/lean"}>
            Lean sources <ArrowUpRight size={16} aria-hidden="true" />
          </a>
          <a href="#scope">
            Scope and verification <ArrowRight size={16} aria-hidden="true" />
          </a>
        </nav>
      </header>
      <ProofExplorer groups={groups} />
      <section id="scope" className={s.scope}>
        <h2>Scope and verification</h2>
        <div>
          <p>
            The formalization takes the half-perimeter formula as a definition.
            The <a href={paperUrl + "#sec-shared-label"}>paper</a> explains the
            external tensor result behind it. Whether a price responds to
            information this way remains an empirical question.
          </p>
          <p>
            Run these commands from the repository’s <code>lean</code>{" "}
            directory. The six audits cover the original model and rotation
            argument, <a href={source + "V2.md"}>directed information</a>,{" "}
            <a href={source + "InformationValue.md"}>information value</a>,{" "}
            <a href={source + "Support.md"}>support and smoothing</a> and{" "}
            <a href={source + "MedianBounds.md"}>missing quotes</a>.
          </p>
          <pre tabIndex={0}>
            <code>
              {
                'set -e -o pipefail\nlake exe cache get\nlake build\nfor f in *Audit.lean; do lake env lean "$f" || exit 1; done | python3 check_axioms.py'
              }
            </code>
          </pre>
        </div>
      </section>
    </div>
  );
}
