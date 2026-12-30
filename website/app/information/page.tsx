import { execFileSync } from "node:child_process";
import { ArrowUpRight, ArrowRight } from "lucide-react";
import { meta, paperUrl, repo } from "../../lib/site";
import revision from "../../generated/revision.json";
import InformationExplorer from "../../components/InformationExplorer";
import EndpointExplorer from "../../components/EndpointExplorer";
import QualityExplorer, {
  type Quality,
} from "../../components/QualityExplorer";
import type { StudyBundle } from "../../lib/information";
import s from "../../components/InformationExplorer.module.css";

export const dynamic = "force-static";
export const metadata = meta(
  "What is a signal worth? · Geometric Tensor Economics",
  "Compare prices alone with order books, trades and timing. Explore a primary forecast evaluation and a later descriptive test of the same fitted rules.",
  "/information/",
  "information",
);

const guide = repo + "/blob/main/";

export default function Information() {
  // Executes only in the static builder. The client receives a compact subset
  // of a verified aggregate, never a path or a data source supplied by a user.
  const bundle: StudyBundle & { quality: Quality | null } = JSON.parse(
    execFileSync("python3", ["scripts/information.py"], {
      encoding: "utf8",
      maxBuffer: 2 * 1024 * 1024,
    }),
  );
  const { first, second } = bundle.studies;
  const checks = [
    ...(bundle.quality ? ["python3 -m experiments.quality_brief"] : []),
    ...(revision.href ? ["python3 -m experiments.paper_release --check"] : []),
    ...(bundle.scheduled_each
      ? ["python3 -m experiments.v2_repeat --design-only"]
      : []),
    ...(first && second
      ? [
          "python3 -m experiments.v2_repeat --expect-first " +
            first.report_sha256 +
            " --expect-second " +
            second.report_sha256,
        ]
      : Object.entries(bundle.studies).flatMap(([run, study]) =>
          study
            ? [
                "python3 -m experiments.public_check --run " +
                  run +
                  " --expect-report-sha256 " +
                  study.report_sha256,
              ]
            : [],
        )),
  ];
  return (
    <div className={"wrap " + s.page}>
      <header className={s.head}>
        <div className={s.kicker}>GTE-ADE V2 · BTC/USD</div>
        <h1>What is a signal worth?</h1>
        <p>
          Can order books and trades tell us where prices will move next? We
          also test whether geometry (G) and tensor features (T) help when the
          observations stay the same.
        </p>
        {revision.href && (
          <div>
            <a className="textlink" href={revision.href}>
              Read the working paper (PDF) <ArrowUpRight aria-hidden />
            </a>
          </div>
        )}
        {bundle.quality && (
          <a className="textlink" href="#measurement">
            Explore missing observations and delays <ArrowRight aria-hidden />
          </a>
        )}
        {bundle.synthetic && (
          <strong className={s.warning}>
            Synthetic rehearsal · No market evidence
          </strong>
        )}
      </header>
      <InformationExplorer bundle={bundle} />
      {bundle.quality && <QualityExplorer evidence={bundle.quality} />}
      {bundle.quality && <EndpointExplorer data={bundle.quality.endpoints} />}
      <section className={s.references} aria-labelledby="resources">
        <h2 id="resources">Trace the evidence</h2>
        <nav aria-label="Evidence and protocols">
          <a href="/sources/">
            Source registry <ArrowRight aria-hidden />
          </a>
          <a href={guide + "experiments/information-protocol.md"}>
            Four-cell protocol <ArrowUpRight aria-hidden />
          </a>
          <a href={guide + "experiments/v2-amendment.md"}>
            Pre-scoring changes <ArrowUpRight aria-hidden />
          </a>
          <a href={guide + "experiments/v2-protocol.md"}>
            Original V2 protocol <ArrowUpRight aria-hidden />
          </a>
          <a href={guide + "experiments/v2-repeat.md"}>
            Later-period protocol <ArrowUpRight aria-hidden />
          </a>
          {bundle.scheduled_each && (
            <a href={guide + "benchmarks/v2/second/design.json"}>
              Design commitment <ArrowUpRight aria-hidden />
            </a>
          )}
          {first && (
            <a href={repo + "/tree/main/benchmarks/v2/first/"}>
              Primary aggregates <ArrowUpRight aria-hidden />
            </a>
          )}
          {second && (
            <a href={repo + "/tree/main/benchmarks/v2/second/"}>
              Later aggregates <ArrowUpRight aria-hidden />
            </a>
          )}
          <a href={guide + "docs/information-quality.md"}>
            Information quality report <ArrowUpRight aria-hidden />
          </a>
          <a href={guide + "docs/liquidity-service.md"}>
            Missed forecasts and uptime <ArrowUpRight aria-hidden />
          </a>
          <a href={guide + "docs/decision-time.md"}>
            Local processing time <ArrowUpRight aria-hidden />
          </a>
          <a href={guide + "docs/information-plan.md"}>
            What to collect next <ArrowUpRight aria-hidden />
          </a>
          {revision.href && (
            <a href={revision.href}>
              The Value of Market Information (PDF) <ArrowUpRight aria-hidden />
            </a>
          )}
          <a href={paperUrl}>
            Original publication <ArrowRight aria-hidden />
          </a>
          <a href="/experiments/">
            Original hourly experiment <ArrowRight aria-hidden />
          </a>
        </nav>
        {checks.length > 0 && (
          <div className={s.verify}>
            <p>
              Run at the repository root.
              {bundle.scheduled_each &&
                " The design check compares the two seals and the commitment against the methods."}
              {(first || second) &&
                " Report checks verify source digests and aggregate arithmetic."}{" "}
              Public files alone cannot reproduce individual observations, model
              fits, bootstrap draws or fills.
            </p>
            {checks.map((check) => (
              <pre key={check} tabIndex={0}>
                <code>{check}</code>
              </pre>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
