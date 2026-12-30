"use client";

import { useId, useState } from "react";
import { ChevronDown, RotateCcw } from "lucide-react";
import study from "../generated/results.json";
import styles from "./Experiment.module.css";

const { folds, diagnostics, posthoc, metrics } = study;
const scenarios: { fee: number; [model: string]: number }[] = study.sensitivity;
const limit = Math.ceil(
  Math.max(...folds.map((f) => Math.abs(f.loss_diff_bp2))),
);
const total = folds.reduce((sum, f) => sum + f.n, 0);

const models: Record<string, [string, string]> = {
  shared: [
    "Shared ridge",
    "Extends the pairwise regression with an adjustment for the connection between the two sources.",
  ],
  pair: [
    "Pairwise ridge",
    "Uses three distances and a quote adjustment based on the average distance from each source to Kraken.",
  ],
  plain: [
    "Plain ridge",
    "Uses returns, volumes, the price gap and directional information estimates.",
  ],
  full: [
    "Full ridge",
    "Adds the shared signal from uncompressed distances to the pairwise regression. The other inputs stay fixed.",
  ],
  pricing: [
    "Direct pricing",
    "Uses the geometric quote adjustment itself as the forecast, without fitting a regression.",
  ],
  factor: [
    "Market factor",
    "Fits a linear regression on the average one-hour log return across all three exchanges.",
  ],
  momentum: [
    "Momentum",
    "Assumes Kraken’s most recent hourly log return will repeat.",
  ],
  reversal: [
    "Reversal",
    "Uses the negative of Kraken’s most recent hourly log return.",
  ],
  spread: [
    "Raw spread",
    "Uses the gap between the mean log price on the two outside exchanges and Kraken’s log price.",
  ],
  trees: [
    "Random forest",
    "Fits 100 regression trees to the plain model’s inputs and the three distances.",
  ],
  zero: [
    "Zero return",
    "Forecasts no change in price. It holds no position and makes no directional calls.",
  ],
};

function signed(value: number, places = 2) {
  const magnitude = Math.abs(value).toFixed(places);
  const prefix = Number(magnitude) === 0 ? "" : value < 0 ? "−" : "+";
  return prefix + magnitude;
}

function percent(value: number | null) {
  return value === null ? "—" : (value * 100).toFixed(2) + "%";
}

function Bar({
  value,
  low,
  high,
}: {
  value: number;
  low: number;
  high: number;
}) {
  const zero = (-low / (high - low)) * 100;
  const width = (Math.abs(value) / (high - low)) * 100;
  return (
    <span className={styles.track} aria-hidden="true">
      <span className={styles.origin} style={{ left: zero + "%" }} />
      {value !== 0 && (
        <span
          className={styles.bar}
          style={{
            left: (value < 0 ? zero - width : zero) + "%",
            width: width + "%",
          }}
        />
      )}
    </span>
  );
}

function ForecastWindows() {
  const [omitted, setOmitted] = useState<number[]>([]);
  const selected = folds.filter((_, i) => !omitted.includes(i));
  const count = selected.reduce((sum, f) => sum + f.n, 0);
  const delta =
    selected.reduce((sum, f) => sum + f.loss_diff_bp2 * f.n, 0) / (count || 1);
  const lower = selected.filter((f) => f.loss_diff_bp2 < 0).length;
  const [lo, hi] = diagnostics.intervals["24"];

  return (
    <section aria-labelledby="forecast-windows">
      <h2 id="forecast-windows">Did the shared signal improve the forecast?</h2>
      <p className={styles.lead}>
        The new signal accounts for the connection between Coinbase and Bitstamp
        when forecasting returns on Kraken. Each bar shows the change in mean
        squared error after adding it to the pairwise model. Negative values
        mean lower error.
      </p>
      <div className={styles.comparison}>
        <fieldset className={styles.windows}>
          <legend className={styles.sr}>
            Include test windows starting in December 2026 UTC
          </legend>
          <div className={styles.plotHead} aria-hidden="true">
            <span>Start</span>
            <span className={styles.direction}>
              <span>Lower error</span>
              <span>Higher error</span>
            </span>
            <span>Δ bp²</span>
            <span>Count</span>
          </div>
          {folds.map(({ loss_diff_bp2: change, n }, i) => {
            const start = 15 + i * 2;
            const checked = !omitted.includes(i);
            return (
              <label key={start} className={styles.window} data-off={!checked}>
                <span className={styles.date}>
                  <input
                    type="checkbox"
                    checked={checked}
                    aria-label={`Include December ${start}, ${n} forecasts, error change ${signed(change, 3)} squared basis points`}
                    onChange={() =>
                      setOmitted(
                        checked
                          ? [...omitted, i]
                          : omitted.filter((id) => id !== i),
                      )
                    }
                  />
                  Dec {start}
                </span>
                <span className={styles.windowBar} data-favorable={change < 0}>
                  <Bar value={change} low={-limit} high={limit} />
                </span>
                <span className={styles.number} data-favorable={change < 0}>
                  {signed(change, 3)}
                </span>
                <span className={styles.count}>{n}</span>
              </label>
            );
          })}
          <div className={styles.plotFoot}>
            <span>Window starts in December 2026, UTC</span>
            <button
              type="button"
              disabled={!omitted.length}
              onClick={() => setOmitted([])}
            >
              <RotateCcw size={14} aria-hidden="true" /> Reset
            </button>
          </div>
        </fieldset>
        <div className={styles.reading}>
          <div aria-live="polite" aria-atomic="true">
            <p className={styles.readingTitle}>Mean change in error</p>
            <p className={styles.big} data-favorable={delta < 0}>
              {count ? signed(delta, 3) : "—"} <span>bp²</span>
            </p>
            <p>
              {count ? (
                <>
                  Across <strong>{count} forecasts</strong>, the shared signal
                  lowered error in{" "}
                  <strong>
                    {lower} of {selected.length}
                  </strong>{" "}
                  selected {selected.length === 1 ? "window" : "windows"}.
                </>
              ) : (
                "Select at least one window to calculate the mean."
              )}
            </p>
          </div>
          <p className={styles.hint}>
            Try excluding December 15. The count shows how many forecasts each
            window contributes to the mean. The models stay fixed.
          </p>
        </div>
      </div>
      <div className={styles.notes}>
        <p>
          <strong>Full sample.</strong> The 24-hour block interval across all{" "}
          {total} forecasts runs from {signed(lo, 3)} to {signed(hi, 3)} squared
          basis points (bp²). It includes zero. A missing Coinbase bar ruled out
          60 decisions.
        </p>
        <p>
          <strong>Duplicate test.</strong> In a follow-up, adding a copy of the
          pairwise signal changed error by {signed(posthoc.pair.delta_bp2, 3)}{" "}
          bp². Copying an input can reduce its effective regression penalty
          without adding information.
        </p>
      </div>
    </section>
  );
}

function ModelTable() {
  const [fee, setFee] = useState(10);
  const [opened, setOpened] = useState<string | null>(null);
  const id = useId();
  const row = scenarios.find((s) => s.fee === fee)!;
  const returns = metrics.map((m) => row[m.model] * 100);
  const low = Math.min(-1, Math.floor(Math.min(...returns)));
  const high = Math.max(1, Math.ceil(Math.max(...returns)));

  return (
    <section aria-labelledby="fee-scenarios" className={styles.fees}>
      <h2 id="fee-scenarios">How sensitive were returns to fees?</h2>
      <p className={styles.lead}>
        Choose a one-way charge to compare simulated returns over 14 days. The
        same forecasts and positions drive every scenario. One basis point (bp)
        is 0.01%.
      </p>
      <fieldset className={styles.feeChoices}>
        <legend>Fee per trade</legend>
        <div>
          {scenarios.map(({ fee: bps }) => (
            <label key={bps}>
              <input
                type="radio"
                name={id}
                checked={bps === fee}
                onChange={() => setFee(bps)}
              />
              <span>{bps} bp</span>
            </label>
          ))}
        </div>
      </fieldset>
      <p className={styles.summary} aria-live="polite" aria-atomic="true">
        At {fee} bp, shared ridge returned{" "}
        <strong>{signed(row.shared * 100)}%</strong>, pairwise ridge{" "}
        <strong>{signed(row.pair * 100)}%</strong> and direct pricing{" "}
        <strong>{signed(row.pricing * 100)}%</strong>.
      </p>
      <table className={styles.models}>
        <caption className={styles.sr}>
          Model comparison at {fee} basis points per unit traded
        </caption>
        <thead>
          <tr>
            <th scope="col">Model</th>
            <th scope="col" className={styles.returnsPlot}>
              <span className={styles.axis}>
                <span>{signed(low, 0)}%</span>
                <span>Net return</span>
                <span>{signed(high, 0)}%</span>
              </span>
            </th>
            <th scope="col">Net</th>
            <th scope="col">MSE (bp²)</th>
            <th scope="col" className={styles.extra}>
              Hit rate
            </th>
            <th scope="col" className={styles.extra}>
              Turnover
            </th>
          </tr>
        </thead>
        {metrics.map((metric, i) => {
          const {
            model,
            gross,
            turnover,
            mse,
            hit,
            sharpe,
            sortino,
            drawdown,
          } = metric;
          const [name, description] = models[model];
          const expanded = opened === model;
          const detailsId = `${id}-${model}`;
          return (
            <tbody key={model}>
              <tr data-expanded={expanded}>
                <th scope="row">
                  <button
                    type="button"
                    aria-expanded={expanded}
                    aria-controls={detailsId}
                    onClick={() => setOpened(expanded ? null : model)}
                  >
                    <ChevronDown size={15} aria-hidden="true" /> {name}
                  </button>
                </th>
                <td
                  className={styles.returnsPlot}
                  data-favorable={returns[i] >= 0}
                >
                  <Bar value={returns[i]} low={low} high={high} />
                </td>
                <td className={styles.number} data-favorable={returns[i] >= 0}>
                  {signed(returns[i])}%
                </td>
                <td>{(mse * 1e8).toFixed(2)}</td>
                <td className={styles.extra}>{percent(hit)}</td>
                <td className={styles.extra}>{turnover.toFixed(2)}×</td>
              </tr>
              <tr id={detailsId} hidden={!expanded}>
                <td colSpan={6} className={styles.detail}>
                  <p>{description}</p>
                  <dl>
                    <div>
                      <dt>Gross return</dt>
                      <dd>{signed(gross * 100, 3)}%</dd>
                    </div>
                    <div>
                      <dt>Trading cost</dt>
                      <dd>{((turnover * fee) / 100).toFixed(3)}%</dd>
                    </div>
                    <div className={styles.smallOnly}>
                      <dt>Hit rate</dt>
                      <dd>{percent(hit)}</dd>
                    </div>
                    <div className={styles.smallOnly}>
                      <dt>Turnover</dt>
                      <dd>{turnover.toFixed(2)}×</dd>
                    </div>
                    {fee === 10 && (
                      <>
                        <div>
                          <dt>Max. drawdown</dt>
                          <dd>{percent(drawdown)}</dd>
                        </div>
                        <div>
                          <dt>Sharpe</dt>
                          <dd>{sharpe?.toFixed(2) ?? "—"}</dd>
                        </div>
                        <div>
                          <dt>Sortino</dt>
                          <dd>{sortino?.toFixed(2) ?? "—"}</dd>
                        </div>
                      </>
                    )}
                  </dl>
                  {fee === 10 ? (
                    <p>
                      Sharpe and Sortino annualize just {metric.days} days of
                      results. A dash means the statistic is undefined.
                    </p>
                  ) : (
                    <p>
                      Choose 10 bp to see drawdown, Sharpe and Sortino from the
                      original simulation.
                    </p>
                  )}
                </td>
              </tr>
            </tbody>
          );
        })}
      </table>
      <div className={styles.notes}>
        <p>
          <strong>Reading the table.</strong> Select a model to see how it
          works. Lower mean squared error (MSE) indicates a closer forecast. The
          hit rate excludes tied signs. Turnover measures total traded value
          relative to starting capital.
        </p>
        <p>
          <strong>Execution assumptions.</strong> Returns use fixed starting
          capital and a one-hour delay. The simulation assumes fills at the last
          trade, allows hypothetical short positions and omits financing and
          market impact.
        </p>
      </div>
    </section>
  );
}

export default function Experiment() {
  return (
    <div className={styles.experiment}>
      <ForecastWindows />
      <ModelTable />
    </div>
  );
}
