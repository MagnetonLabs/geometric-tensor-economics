import { ArrowUpRight, ArrowRight } from "lucide-react";
import { repo, meta, paperUrl } from "../../lib/site";
import study from "../../generated/results.json";

export const metadata = meta(
  "GTE-ADE · Geometric Tensor Economics",
  "Inspect the research engine, model forecasts, costs and replication instructions from Magneton Labs.",
  "/engine/",
  "engine",
);
const models = [
  ["shared", "Shared ridge"],
  ["pair", "Pairwise ridge"],
  ["pricing", "Direct formula"],
  ["zero", "No change"],
];
function pct(n: number) {
  return ((n > 0 ? "+" : "") + (n * 100).toFixed(2) + "%").replace("-", "−");
}
export default function Engine() {
  return (
    <div className="wrap lab">
      <div className="heading">
        <div className="eyebrow">
          Magneton Labs <span /> GTE-ADE
        </div>
        <h1>Alpha Discovery Engine</h1>
        <p>
          The research question is whether a third market’s response to shared
          information can be predicted more accurately than it can from ordinary
          market data alone.
        </p>
        <div className="actions">
          <a className="action" href={repo}>
            Open source code <ArrowUpRight />
          </a>
          <a className="action secondary" href="/experiments/">
            View experiment <ArrowRight />
          </a>
        </div>
      </div>
      <section>
        <div className="eyebrow">01 · Measurement</div>
        <h2>From a quote gap to a forecast</h2>
        <p>
          The first study measures hourly Bitcoin moves at three venues. The
          algorithm uses the last 48 returns at three horizons to locate each
          venue in a space of return distributions. It then calculates how much
          extra it would cost to share one outside report with Kraken.
        </p>
        <p>
          That cost sets the fraction of the gap between Kraken and the other
          two markets that the formula expects Kraken to close. The model treats
          the two outside quotes as a shared message. The prices alone cannot
          tell us whether they came from the same news.
        </p>
        <a className="textlink" href={paperUrl + "#sec-shared-label"}>
          Read the derivation <ArrowRight />
        </a>
      </section>
      <section>
        <div className="eyebrow">02 · Evaluation</div>
        <h2>What survives trading costs?</h2>
        <p>
          The simulation uses one hour of delay, fixed initial capital and
          hypothetical long or short positions. The charge is ten basis points
          each way on actual changes in exposure. The result depends on the
          assumed fills and fees.
        </p>
        <table>
          <thead>
            <tr>
              <th>Model</th>
              <th>Gross</th>
              <th>Cost</th>
              <th>Net</th>
            </tr>
          </thead>
          <tbody>
            {models.map(([key, label]) => {
              const row = study.metrics.find((m) => m.model === key)!;
              return (
                <tr key={key}>
                  <td>{label}</td>
                  <td>{pct(row.gross)}</td>
                  <td>{pct(-row.cost)}</td>
                  <td>{pct(row.net)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        <p>
          The direct formula lost money. The positive shared regression result
          was sensitive to fees and the choice of inputs. We have no evidence
          here of an executable advantage.
        </p>
        <a className="textlink" href="/experiments/">
          Try other fees <ArrowRight />
        </a>
      </section>
      <section>
        <div className="eyebrow">03 · Reproduction</div>
        <h2>Run the engine locally</h2>
        <p>
          The repository contains source code, tests, aggregate measurements and
          input digests. Run the commands below in a local clone with uv
          installed. They launch the interactive research dashboard. There is no
          order submission.
        </p>
        <pre tabIndex={0}>
          <code>
            {
              "uv sync --locked --python 3.12\nuv run python -m pytest -q\nuv run streamlit run dashboard/research.py --server.address 127.0.0.1"
            }
          </code>
        </pre>
        <p>
          Exact historical replay requires the matching exchange archives. The
          public project excludes raw quotes and per-decision records. Later
          downloads can differ.
        </p>
        <div className="actions">
          <a className="textlink" href={repo + "#replaying-the-original-study"}>
            Replication notes <ArrowUpRight />
          </a>{" "}
          <a className="textlink" href={repo + "/blob/main/docs/feeds.md"}>
            Data sources <ArrowUpRight />
          </a>
        </div>
      </section>
    </div>
  );
}
