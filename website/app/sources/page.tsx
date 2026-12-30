import { ArrowUpRight } from "lucide-react";
import registry from "../../../config/information-sources.json";
import SourceExplorer from "../../components/SourceExplorer";
import s from "../../components/SourceExplorer.module.css";
import { meta, repo } from "../../lib/site";

export const metadata = meta(
  "Information source registry · Geometric Tensor Economics",
  "Trace collection paths from market trades to economic releases. Inspect shared origins, receipt rules, acquisition costs and gaps in the evidence.",
  "/sources/",
  "sources",
);

export default function Sources() {
  const date = new Date(registry.as_of_utc).toLocaleDateString("en-GB", {
    timeZone: "UTC",
    day: "numeric",
    month: "long",
    year: "numeric",
  });
  return (
    <div className="wrap">
      <header className={"heading " + s.head}>
        <time dateTime={registry.as_of_utc}>Snapshot · {date} UTC</time>
        <h1>Information sources</h1>
        <p>
          A single trade can appear in several feeds and an hourly candle. Trace
          its origin, timing and possible duplicates.
        </p>
        <nav className="actions" aria-label="Source files">
          <a
            href={repo + "/blob/main/docs/source-registry.md"}
            className="textlink"
          >
            Registry guide <ArrowUpRight aria-hidden />
          </a>
          <a
            href={repo + "/blob/main/config/information-sources.json"}
            className="textlink"
          >
            Registry JSON <ArrowUpRight aria-hidden />
          </a>
        </nav>
      </header>
      <SourceExplorer sources={registry.sources} />
    </div>
  );
}
