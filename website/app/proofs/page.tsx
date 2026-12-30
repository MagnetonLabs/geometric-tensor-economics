import parse from "html-react-parser";
import { ArrowRight, ArrowUpRight } from "lucide-react";
import "katex/dist/katex.min.css";
import ProofExplorer from "../../components/ProofExplorer";
import s from "../../components/ProofExplorer.module.css";
import proofs from "../../generated/proofs.json";
import { meta, paperUrl, repo } from "../../lib/site";

export const metadata = meta(
  "Lean proofs · Geometric Tensor Economics",
  "Search 20 Lean 4 theorems on network costs, shared information, dealer prices and target rotation. Inspect the assumptions and source of each proof.",
  "/proofs/",
  "proofs",
);

const topics = [
  {
    title: "Finite graph costs",
    description:
      "Each edge carries a load. The network cost sums each load times the distance it travels.",
    rows: proofs.slice(0, 7),
  },
  {
    title: "Three-site extension",
    description:
      "The shared price starts at half the triangle’s perimeter. These results bound the cost of reaching the third site.",
    rows: proofs.slice(7, 10),
  },
  {
    title: "Quadratic price",
    description:
      "Total weight must be positive. The interval and stability bounds also require nonnegative individual weights. The updates use a fixed target.",
    rows: proofs.slice(10, 17),
  },
  {
    title: "Target rotation",
    description:
      "Keep one edge fixed and vary which venue receives the report. A segment addition law restricts how log odds can respond to cost.",
    rows: proofs.slice(17),
  },
];

const source = repo + "/blob/main/lean/";

export default function Proofs() {
  const groups = topics.map((topic) => ({
    ...topic,
    rows: topic.rows.map(({ name, file, line, html }) => ({
      name,
      file,
      line,
      href: source + file + "#L" + line,
      summary: parse(html),
      terms: html.replace(/<[^>]+>/g, " "),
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
            directory. The two audits print the axioms used by the proofs in{" "}
            <a href={source + "Audit.lean"}>the core model</a> and{" "}
            <a href={source + "RotationAudit.lean"}>the rotation argument</a>.
          </p>
          <pre tabIndex={0}>
            <code>
              {
                "lake exe cache get\nlake build\nlake env lean Audit.lean\nlake env lean RotationAudit.lean"
              }
            </code>
          </pre>
        </div>
      </section>
    </div>
  );
}
