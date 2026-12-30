import { ArrowRight, BookOpen, Download, ArrowUpRight } from "lucide-react";
import Geometry from "../components/Geometry";
import { site, alpha, meta, paperUrl, pdf, blogUrl } from "../lib/site";
import study from "../generated/results.json";
import revision from "../generated/revision.json";

export const metadata = meta(
  site + " — YonedaAI Research",
  "How much should a third market adjust when two others already carry the same news? Read the paper, inspect the proofs and explore the Bitcoin study.",
  "/",
  "home",
);
const windows = study.folds;
const scale = Math.max(1, ...windows.map((w) => Math.abs(w.loss_diff_bp2)));
const gain = study.diagnostics.delta_bp2;
const titles = [
  [
    "01",
    "The original paper",
    "Follow the argument from the cost of a shared bit to a market quote.",
    paperUrl,
  ],
  [
    "02",
    "The companion essay",
    "See how a duplicate predictor changed our interpretation of the experiment.",
    blogUrl,
  ],
  [
    "03",
    "The formal proofs",
    "Read the assumptions behind the original model and the new proofs of information value.",
    "/proofs/",
  ],
  [
    "04",
    "The research engine",
    "Trace how observations become forecasts and how we account for costs.",
    "/engine/",
  ],
  [
    "05",
    "The information study",
    "Compare forecasts with and without order books, trades and delivery times.",
    "/information/",
  ],
  ...(revision.href
    ? [
        [
          "06",
          "The Value of Market Information",
          "Read the follow-up working paper with the two forecast periods, data quality checks and cost simulations (PDF).",
          revision.href,
        ],
      ]
    : []),
];
export default function Home() {
  return (
    <>
      <div className="wrap hero">
        <div className="introduction">
          <div className="eyebrow">
            <span /> Mathematical economics
          </div>
          <h1>
            Geometric
            <br />
            Tensor Economics
          </h1>
          <p className="lede">
            When two markets already reflect the same news, how far should a
            third market move?
          </p>
          <p className="byline">
            Matthew Long <i /> YonedaAI Research <i /> Magneton Labs
          </p>
          <div className="actions">
            <a className="action" href={paperUrl}>
              <BookOpen /> Read the original paper
            </a>
            <a className="action secondary" download href={pdf}>
              <Download /> Download PDF
            </a>
          </div>
        </div>
        <Geometry />
      </div>
      <section className="paper-strip">
        <div className="wrap findings">
          <div>
            <div className="eyebrow">
              First study <span /> BTC/USD
            </div>
            <h2>What the first test found</h2>
            <p>
              Adding the geometric signal reduced average forecast error
              slightly. Duplicating an existing input improved it more. The
              experiment leaves the source of the gain unresolved.
            </p>
            <a href="/experiments/" className="textlink">
              Explore the experiment <ArrowRight />
            </a>
          </div>
          <figure className="foldChart">
            <figcaption>
              Change in mean squared error <span>bp²</span>
            </figcaption>
            <div className="foldLine">
              {windows.map((w, i) => (
                <div className="window" key={i}>
                  <span
                    className={w.loss_diff_bp2 < 0 ? "neg" : "pos"}
                    style={{
                      height: (Math.abs(w.loss_diff_bp2) / scale) * 43 + "%",
                    }}
                  >
                    <em>{w.loss_diff_bp2.toFixed(1).replace("-", "−")}</em>
                  </span>
                </div>
              ))}
            </div>
            <div className="chartNote">
              <span>Seven consecutive forecast windows</span>
              <span>Mean {gain.toFixed(3).replace("-", "−")}</span>
            </div>
            <p>Values below zero favor the model with the shared signal.</p>
          </figure>
        </div>
      </section>
      <section className="wrap reading">
        <div className="eyebrow">Research materials</div>
        <h2>Explore the work</h2>
        {titles.map(([n, title, desc, url]) => (
          <a key={n} href={url}>
            <span>{n}</span>
            <h3>{title}</h3>
            <p>{desc}</p>
            <ArrowUpRight />
          </a>
        ))}
        <a href={alpha} className="textlink">
          View the original publication on alphaXiv <ArrowUpRight />
        </a>
      </section>
    </>
  );
}
