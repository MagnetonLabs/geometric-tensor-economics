import {
  type Study,
  type Comparison,
  effects,
  formula,
  number,
  interval,
  periods,
  periodNames,
  repetitionLabels,
  count,
  percent,
  gates,
} from "../lib/information";
import s from "./InformationExplorer.module.css";

function contrastLabel(key: string) {
  const cell = effects.find((e) => e.key === key);
  if (cell) return formula(cell.pair);
  const [h, kind] = key.split("_");
  const labels: Record<string, string> = {
    combined: "V2 versus ridge",
    zero: "V2 versus no change",
    winner: "V2 versus reference",
    tensor: "Add T to G",
    geometry: "Add G to T",
    trees: "Add G + T to trees",
  };
  return h + " s · " + labels[kind];
}

export default function PeriodComparison({
  first,
  second,
  comparison,
}: {
  first: Study;
  second: Study;
  comparison: Comparison;
}) {
  const pair = { first, second };
  const flags = periods.flatMap((period) =>
    Object.entries(comparison.monte_carlo_flags[period]).map(([key, flag]) => ({
      period,
      key,
      flag,
    })),
  );
  return (
    <section className={s.section} aria-labelledby="window-comparison">
      <div className={s.kicker}>
        Both periods · 5 s consensus · 120 s blocks
      </div>
      <h2 id="window-comparison" tabIndex={-1}>
        Did the direction repeat?
      </h2>
      <p>
        Both periods share a fitted model and receiver. Agreement is
        descriptive. We keep the two sets of p-values separate.
        {comparison.delayed && (
          <strong> Handoff · {comparison.timing_status}.</strong>
        )}
      </p>
      <p>
        A repeated or reversed sign requires a Holm-adjusted p-value of at most
        0.05 in each period’s 23 tests. Otherwise the comparison is unresolved.
        Positive gains mean lower error. For the interaction, positive means the
        feature gain was larger with richer inputs, even if both gains were
        negative.
      </p>
      <p className={s.note}>
        Mean gains in bp² with pointwise 95% intervals. Holm 5 and Holm 23 give
        the adjusted p-values within each period. A dash means unavailable.
      </p>
      <ul className={s.repeatList}>
        {effects.map(({ key, pair: letters, name }) => (
          <li key={key} data-comparison={key}>
            <div className={s.measure}>
              <span>{formula(letters)}</span>
              {name}
            </div>
            {periods.map((period) => {
              const row = pair[period].tests["120"][key];
              return (
                <div key={period} className={s.outcome} data-window={period}>
                  <span>{periodNames[period]}</span>
                  <strong>{number(row.mean, true)}</strong>
                  <div>{interval(row)}</div>
                  <small>
                    Holm 5 <b>{number(row.family_p)}</b>
                  </small>
                  <small>
                    Holm 23 <b>{number(row.p_holm)}</b>
                  </small>
                </div>
              );
            })}
            <div className={s.repetition} data-repeated={comparison.signs[key]}>
              {repetitionLabels[comparison.signs[key]]}
            </div>
          </li>
        ))}
      </ul>
      <details>
        <summary>Which decision rules held in both periods?</summary>
        <table>
          <thead>
            <tr>
              <th scope="col">Rule</th>
              <th scope="col">Primary</th>
              <th scope="col">Later</th>
              <th scope="col">Both</th>
            </tr>
          </thead>
          <tbody>
            {(Object.keys(gates) as Array<keyof typeof gates>).map((key) => (
              <tr key={key}>
                <th scope="row">{gates[key]}</th>
                <td>{first.gating[key] ? "Met" : "Unmet"}</td>
                <td>{second.gating[key] ? "Met" : "Unmet"}</td>
                <td>{comparison.criteria_met_in_both[key] ? "Yes" : "No"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p>
          Only the primary period determines the study decision. Agreement
          carries no additional error-rate guarantee across periods.
        </p>
      </details>
      <details>
        <summary>Timing, coverage and volatility</summary>
        <p>
          The second request came {number(comparison.request_gap_s)} s after the
          first period closed. The gap between the last and first receipts was{" "}
          {number(comparison.receipt_gap_s)} s. Handoff ·{" "}
          {comparison.timing_status}.{" "}
          {comparison.crossed_utc_date
            ? "The UTC date changed."
            : "Both periods fell on one UTC date."}{" "}
          Each period starts with fresh book history and simulated balances.
        </p>
        <p>
          The development cutoff divides matched five-second forecasts by recent
          midquote variation. Data coverage, activity and model age may all
          change together.
        </p>
        <dl>
          {periods.map((period) => {
            const { low, high } = comparison.volatility_five_seconds[period];
            const data = pair[period];
            return (
              <div key={period}>
                <dt>
                  {periodNames[period]} · {count(data.scored["5"])} of{" "}
                  {count(data.scheduled)} scored
                </dt>
                <dd>
                  Low {count(low.n)} ({percent(low.share)}) · High{" "}
                  {count(high.n)} ({percent(high.share)})
                </dd>
              </div>
            );
          })}
        </dl>
        <p>
          The 95th percentile of time since local receipt at valid venue marks
          measures book age. The bounded share counts all recorded books with a
          plausible clock interval. Neither measures network latency directly.
        </p>
        <table>
          <thead>
            <tr>
              <th scope="col">Venue</th>
              <th scope="col">Primary</th>
              <th scope="col">Later</th>
            </tr>
          </thead>
          <tbody>
            {["Coinbase", "Kraken", "Bitstamp"].map((venue) => {
              const key = venue.toLowerCase();
              return (
                <tr key={venue}>
                  <th scope="row">{venue}</th>
                  {periods.map((period) => (
                    <td key={period}>
                      {number(pair[period].clocks[key].age_ms)} ms
                      <br />
                      {percent(pair[period].clocks[key].bounded)} bounded
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </details>
      <details>
        <summary>
          Bootstrap sensitivity near the cutoff ({flags.length})
        </summary>
        <p>
          These raw p-values fell within two Monte Carlo standard errors of
          their rank-specific Holm cutoff among 23 tests. With 4,999 resamples,
          values near the boundary may change under resampling. The flags leave
          the fixed decisions unchanged.
        </p>
        {flags.length > 0 && (
          <dl>
            {flags.map(({ period, key, flag }) => (
              <div key={period + key}>
                <dt>
                  {periodNames[period]} · {contrastLabel(key)} · Rank{" "}
                  {flag.rank}
                </dt>
                <dd>
                  p {number(flag.p_raw)} · Cutoff {number(flag.critical)} · SE{" "}
                  {number(flag.monte_carlo_se)}
                </dd>
              </div>
            ))}
          </dl>
        )}
      </details>
      <a className="textlink" href="#choose-period">
        Back to period selection ↑
      </a>
    </section>
  );
}
