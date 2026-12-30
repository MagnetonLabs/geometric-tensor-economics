"use client";

import { useState } from "react";
import s from "./InformationExplorer.module.css";

import {
  type Value,
  type Study,
  type Scores,
  type Test,
  type Period,
  type StudyBundle,
  count,
  number,
  percent,
  interval,
  formula,
  effects,
  periods,
  periodNames,
  gates,
} from "../lib/information";
import PeriodComparison from "./PeriodComparison";
const cells = {
  A: ["Prices", "Ridge"],
  B: ["Prices", "Ridge + G + T"],
  C: ["Prices + market data", "Ridge"],
  D: ["Prices + market data", "Ridge + G + T"],
};

const controls: Record<string, string> = {
  zero: "No change",
  raw_spread: "Cross-venue spread",
  volume: "Depth-weighted level",
  imbalance: "Book imbalance",
  kalman: "Kalman filter",
  lead_lag: "Lead–lag",
  var: "Vector autoregression",
  linear: "Ordinary ridge",
  boost: "Boosted trees",
  geometry: "Ridge + G",
  tensor: "Ridge + T",
  gte: "Ridge + G + T",
  boost_gte: "Trees + G + T",
};

function difference(scores: Scores, pair: string): Value {
  const [left, right, a, b] = [...pair].map((cell) => scores[cell].mse_bp2);
  if (left === null || right === null) return null;
  if (pair.length === 2) return left - right;
  return a === null || b === null ? null : left - right - (a - b);
}

function finding(test: Test) {
  if (test.status !== "ok")
    return (
      (
        {
          constant: "Constant differences",
          no_pairs: "No pairs",
          insufficient_blocks: "Too few blocks",
          unusable_resamples: "Unusable resamples",
        } as Record<string, string>
      )[test.status] ?? "Untestable"
    );
  if (!test.significant || !test.mean) return "Unresolved";
  return test.mean > 0 ? "Positive" : "Negative";
}

function Options({
  label,
  choices,
  value,
  onChange,
}: {
  label: string;
  choices: Record<string, string>;
  value: string;
  onChange: (selection: string) => void;
}) {
  return (
    <div className={s.options} role="group" aria-label={label}>
      <span>{label}</span>
      {Object.entries(choices).map(([key, name]) => (
        <button
          type="button"
          key={key}
          aria-pressed={key === value}
          onClick={() => onChange(key)}
        >
          {name}
        </button>
      ))}
    </div>
  );
}

function Coverage({ study, horizon }: { study: Study; horizon: string }) {
  const stages = [
    ["Scheduled seconds", study.scheduled],
    ["Fresh books", study.valid],
    ["Six valid marks", study.eligible],
    ["Scored at " + horizon + " s", study.scored[horizon]],
  ] as const;
  return (
    <section className={s.section} aria-labelledby="coverage">
      <h2 id="coverage">Which seconds counted?</h2>
      <div className={s.coverage}>
        {stages.map(([name, n]) => (
          <div key={name}>
            {name}
            <strong>
              {count(n)}
              <small>{percent(n / study.scheduled)}</small>
            </strong>
            <div className={s.track} aria-hidden>
              <i style={{ width: (n / study.scheduled) * 100 + "%" }} />
            </div>
          </div>
        ))}
      </div>
      <p>
        Every model needs a book message from all three venues in the preceding
        second at every mark, six consecutive valid marks for inputs and an
        uninterrupted path to the target. Gaps reset history. Requiring fresh
        books can favor active periods. Overlapping windows make these
        observations dependent.
      </p>
    </section>
  );
}

function Benchmarks({
  scores,
  reference,
  selection,
}: {
  scores: Scores;
  reference: string;
  selection: string;
}) {
  const max = Math.max(
    ...Object.keys(controls).map((key) => scores[key].mse_bp2 ?? 0),
  );
  return (
    <section className={s.section} aria-labelledby="controls">
      <div className={s.kicker}>{selection}</div>
      <h2 id="controls">Conventional controls and V2</h2>
      <p>
        We selected the ordinary reference using development consensus error at
        this horizon, then froze it. The separate V2 comparison includes
        book-shape distances in G. The four cells above exclude those distances
        and use different feature sets.
      </p>
      <table className={s.bench}>
        <caption>
          Lower mean squared error (MSE) is better. Directional accuracy
          excludes zero predictions and zero outcomes. The count shows the
          remaining pairs for each model. A dash means unavailable.
        </caption>
        <thead>
          <tr>
            <th scope="col">Model</th>
            <th scope="col">MSE (bp²)</th>
            <th scope="col">Direction</th>
            <th scope="col">Pairs</th>
          </tr>
        </thead>
        <tbody>
          {Object.entries(controls).map(([key, name]) => {
            const r = scores[key];
            return (
              <tr key={key} data-model={key}>
                <th scope="row">
                  {name}
                  {reference === key && <small>Development reference</small>}
                </th>
                <td>
                  <div>
                    <span className={s.track} aria-hidden>
                      <i
                        style={{
                          width:
                            (max ? ((r.mse_bp2 ?? 0) / max) * 100 : 0) + "%",
                        }}
                      />
                    </span>
                    {number(r.mse_bp2)}
                  </div>
                </td>
                <td>{r.hit === null ? "—" : (r.hit * 100).toFixed(1) + "%"}</td>
                <td>{count(r.hit_n)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}

function Paired({ rows, family }: { rows: [string, Test][]; family: number }) {
  const extent =
    Math.max(
      ...rows.flatMap(([, r]) =>
        [r.lower, r.mean, r.upper].map((n) => Math.abs(n ?? 0)),
      ),
    ) || 1;
  const point = (x: number) => 50 + 47 * (x / extent);
  return (
    <div className={s.paired}>
      <div className={s.legend} aria-hidden>
        <span>Contrast</span>
        <span>−　 /　 0　 /　 +</span>
        <span>Gain · 95% interval</span>
        <span>Raw p</span>
        <span>Holm {family}</span>
        <span>Holm 23</span>
        <span>Joint sign</span>
      </div>
      {rows.map(([label, r]) => (
        <div className={s.test} key={label}>
          <strong>{label}</strong>
          <div className={s.whisker} aria-hidden>
            {r.lower !== null && r.upper !== null && (
              <i
                style={{
                  left: point(r.lower) + "%",
                  width: point(r.upper) - point(r.lower) + "%",
                }}
              />
            )}
            {r.mean !== null && <b style={{ left: point(r.mean) + "%" }} />}
          </div>
          <div className={s.estimate}>
            <small>Gain · 95% interval </small>
            {number(r.mean, true)} <span>{interval(r)}</span>
          </div>
          <div>
            <small>Raw p </small>
            {number(r.p_raw)}
          </div>
          <div>
            <small>Holm {family} </small>
            {number(r.family_p)}
          </div>
          <div>
            <small>Holm 23 </small>
            {number(r.p_holm)}
          </div>
          <div className={s.sign}>
            <small>Joint sign </small>
            {finding(r)}
          </div>
        </div>
      ))}
    </div>
  );
}

function Evidence({
  study,
  period,
  horizon,
  block,
  setBlock,
}: {
  study: Study;
  period: Period;
  horizon: string;
  block: string;
  setBlock: (choice: string) => void;
}) {
  const tests = study.tests[block];
  const engine = {
    combined: "Versus ridge",
    zero: "Versus no change",
    winner: "Versus reference",
    tensor: "Add T to G",
    geometry: "Add G to T",
    trees: "Add G + T to trees",
  };
  return (
    <section className={s.section} aria-labelledby="paired">
      <div className={s.kicker}>
        {periodNames[period]} · Consensus · {horizon} s
      </div>
      <h2 id="paired">Paired gains and uncertainty</h2>
      <p>
        Each dot gives a mean loss difference in squared log basis points. The
        line shows a pointwise 95% percentile interval around the estimate. The
        center tick marks zero. Positive differences favor the addition. Scales
        vary by panel.
      </p>
      <Options
        label="Block length"
        choices={{ 60: "60 s", 120: "120 s", 300: "300 s" }}
        value={block}
        onChange={setBlock}
      />
      <p className={s.note} role="status">
        {block === "120" ? "Primary block length" : "Sensitivity only"} ·{" "}
        {block} scheduled seconds per block. We used 4,999 paired circular
        resamples. Recentered two-sided tests and pointwise intervals can
        disagree. Changing block length can expose unstable results.
      </p>
      <p>
        Within each period, Holm adjusts p-values across five information tests
        or 18 engine tests. The joint sign requires a corrected p-value at most
        0.05 across all 23 tests. An unresolved difference leaves both benefit
        and harm in question.{" "}
        {period === "second" &&
          "All results for this later period are descriptive."}
      </p>
      {horizon === "5" && (
        <>
          <h3>Information and representation</h3>
          <Paired
            family={5}
            rows={effects.map((e) => [formula(e.pair), tests[e.key]])}
          />
        </>
      )}
      <h3>Engine comparisons</h3>
      <p>
        Each control’s error minus V2 ridge with G + T. The tree comparison uses
        boosted trees on both sides. The reference is{" "}
        {controls[study.winners[horizon]]}.
      </p>
      <Paired
        family={18}
        rows={Object.entries(engine).map(([key, label]) => [
          label,
          tests[horizon + "_" + key],
        ])}
      />
    </section>
  );
}

function Decisions({ study, period }: { study: Study; period: Period }) {
  const rules = study.gating;
  const flags = [
    [
      gates.original_gate,
      rules.original_gate,
      "Reduce ridge MSE by at least 1% and beat ridge, no change and the development reference after the 18-test adjustment.",
    ],
    [
      gates.jointly_supported_representation,
      rules.jointly_supported_representation,
      "Pass the engine test and retain those three gains plus a positive C − D after the 23-test adjustment.",
    ],
    [
      gates.tensor_increment,
      rules.tensor_increment,
      "Meet the representation rule and show a positive joint result for adding T to G.",
    ],
    [
      gates.across_learner_families,
      rules.across_learner_families,
      "Meet the representation rule and show a positive joint result for adding G + T to trees.",
    ],
  ] as const;
  return (
    <section className={s.section} aria-labelledby="decisions">
      <div className={s.kicker}>
        {periodNames[period]} · 5 s consensus · 120 s blocks
      </div>
      <h2 id="decisions">
        {period === "first"
          ? "What met the evidence standard?"
          : "How did the fixed rules behave later?"}
      </h2>
      <p>
        {rules.primary_relative_gain === null
          ? "The relative error comparison with ordinary ridge is unavailable."
          : rules.primary_relative_gain === 0
            ? "V2 and ordinary ridge had the same mean squared error."
            : "V2 had " +
              percent(Math.abs(rules.primary_relative_gain)) +
              (rules.primary_relative_gain > 0 ? " lower" : " higher") +
              " mean squared error than ordinary ridge."}{" "}
        {period === "second" &&
          "These descriptive checks cannot change the original decision. "}
        A missed standard can reflect limited precision, a small gain or a loss.
        This session alone cannot establish a causal mechanism or profitable
        trading.
      </p>
      <div className={s.decisions}>
        {flags.map(([name, passes, rule]) => (
          <div key={name}>
            <strong>{name}</strong>
            <b>{passes ? "Met" : "Unmet"}</b>
            <p>{rule}</p>
          </div>
        ))}
      </div>
      <details>
        <summary>Planned duration and shortfalls</summary>
        <p>
          These are the additional scheduled seconds in each planning estimate
          beyond the fixed session. Zero means the plan fit the session. A dash
          means the duration could not be estimated. The development calculation
          targets 80% power for an individual 1% effect, without guaranteeing
          joint success.
        </p>
        <dl>
          <div>
            <dt>V2 versus ridge</dt>
            <dd>
              {rules.primary_shortfall_seconds === null
                ? "—"
                : count(rules.primary_shortfall_seconds) + " s"}
            </dd>
          </div>
          {effects.map(({ pair, key }) => {
            const missing = rules.information_shortfall_seconds[key];
            return (
              <div key={key}>
                <dt>{formula(pair)}</dt>
                <dd>{missing === null ? "—" : count(missing) + " s"}</dd>
              </div>
            );
          })}
        </dl>
      </details>
    </section>
  );
}

function Attribution({ study }: { study: Study }) {
  return (
    <details>
      <summary>Which inputs contributed?</summary>
      <p>
        Descriptive paired gains for five-second consensus with 120-second
        blocks. Additions build from A to C in order. Omissions remove one group
        from C, keeping all price histories. Overlapping fields prevent adding
        up the omission effects. The product check adds simple pairwise products
        to C.
      </p>
      <dl>
        {Object.entries({
          liquidity: "Add liquidity",
          quote_flow_after_liquidity: "Then quote flow",
          trades_after_both: "Then trades and pressure",
          depth_conditional: "Omit liquidity vs C",
          quotes_conditional: "Omit quotes vs C",
          trades_conditional: "Omit trades vs C",
          coinbase_conditional: "Omit Coinbase fields vs C",
          kraken_conditional: "Omit Kraken fields vs C",
          bitstamp_conditional: "Omit Bitstamp fields vs C",
          source_product_control: "Add products to C",
        }).map(([key, label]) => {
          const r = study.diagnostics[key];
          return (
            <div key={key}>
              <dt>{label}</dt>
              <dd>
                {number(r.mean, true)} <span>{interval(r)}</span>
              </dd>
            </div>
          );
        })}
      </dl>
      <p>
        Values give error reduction in bp² with pointwise 95% intervals. For
        omissions, positive means the full model did better.
      </p>
    </details>
  );
}

function Paper({ study }: { study: Study }) {
  const arb = study.arbitrage;
  return (
    <details>
      <summary>Paper execution and arbitrage</summary>
      <p>
        Only the five-second Coinbase forecasts drive this directional
        simulation. The fixed rule attempts 0.01 BTC when the forecast magnitude
        exceeds the spread plus 22 bp. We allow a 250 ms delay, fees of 10 bp
        per side and an adverse allowance of 1 bp per side. We withhold net USD
        for any model with an unresolved exit. Zero fills provide no evidence of
        executable profit. Net values exclude information and infrastructure
        costs.
      </p>
      <table className={s.paper}>
        <thead>
          <tr>
            <th scope="col">Model</th>
            <th scope="col">Tried</th>
            <th scope="col">Filled</th>
            <th scope="col">Missed</th>
            <th scope="col">Open</th>
            <th scope="col">Net USD</th>
          </tr>
        </thead>
        <tbody>
          {Object.entries(study.paper).map(([key, r]) => (
            <tr key={key}>
              <th scope="row">
                {key === "linear" ? "Ridge" : key === "gte" ? "V2" : key}
              </th>
              <td>{count(r.attempts)}</td>
              <td>{count(r.filled)}</td>
              <td>{count(r.unfilled)}</td>
              <td>{count(r.unresolved)}</td>
              <td>{r.net === null ? "Withheld" : number(r.net, true)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>
        The separate Coinbase–Kraken arbitrage simulation had{" "}
        {count(arb.eligible)} eligible route checks, {count(arb.committed)}{" "}
        commitments, {count(arb.full)} full fills and {count(arb.partial)}{" "}
        partial fills. The simulator also reserves 2 bp on the buy leg for
        rebalancing. Net USD was{" "}
        {arb.net_usd === null ? "withheld" : number(arb.net_usd, true)}. No live
        orders were sent.
      </p>
    </details>
  );
}

export default function InformationExplorer({
  bundle,
}: {
  bundle: StudyBundle;
}) {
  const [period, setPeriod] = useState<Period>("first");
  const {
    studies: { first, second },
    scheduled_each,
    comparison,
  } = bundle;
  const study = bundle.studies[period];
  return (
    <>
      <div className={s.periodBar}>
        <div className={s.kicker} id="choose-period" tabIndex={-1}>
          Choose an evaluation period
        </div>
        {comparison && (
          <a href="#window-comparison" className="textlink">
            Compare both periods ↓
          </a>
        )}
      </div>
      <div className={s.periods} role="group" aria-labelledby="choose-period">
        {periods.map((run) => {
          const data = bundle.studies[run];
          return (
            <button
              key={run}
              type="button"
              aria-controls="period-analysis"
              aria-pressed={period === run}
              data-run={run}
              onClick={() => setPeriod(run)}
            >
              <span>
                {run === "first" ? "Primary evaluation" : "Later stress test"}
              </span>
              <small>{run === "first" ? "Precommitted" : "Descriptive"}</small>
              <span>{data ? "Started " + data.start : "Awaiting report"}</span>
            </button>
          );
        })}
      </div>
      <div className={s.periodStatus} role="status" data-period={period}>
        {!study && (
          <strong>
            Awaiting the final report for the{" "}
            {periodNames[period].toLowerCase()} period.{" "}
          </strong>
        )}
        {scheduled_each !== null
          ? "The design fixes the same fitted rules and " +
            count(scheduled_each) +
            " scheduled seconds for each period. "
          : "The plan applies the same fitted rules in both periods. "}
        {period === "first"
          ? "Only this period determines the precommitted decision."
          : "The later period shares the training data and receiver. Its results cannot replace the primary evaluation."}
        {period === "second" && comparison?.delayed && (
          <strong> Handoff · {comparison.timing_status}.</strong>
        )}
      </div>
      <div id="period-analysis">
        <PeriodExplorer key={period} study={study} period={period} />
      </div>
      {first && second && comparison && (
        <PeriodComparison
          first={first}
          second={second}
          comparison={comparison}
        />
      )}
    </>
  );
}

function PeriodExplorer({
  study,
  period,
}: {
  study: Study | null;
  period: Period;
}) {
  const [target, setTarget] = useState("consensus");
  const [horizon, setHorizon] = useState("5");
  const [block, setBlock] = useState("120");
  const [index, setIndex] = useState(0);
  const effect = effects[index];
  const scores = study?.scores[target][horizon];
  const fixedTarget = target === "consensus" && horizon === "5";
  const selection =
    periodNames[period] +
    " · " +
    (target === "consensus" ? "Consensus" : "Coinbase") +
    " · " +
    horizon +
    " s";
  const test = fixedTarget ? study?.tests["120"][effect.key] : undefined;
  return (
    <>
      <section aria-labelledby="compare" className={s.compare}>
        <h2 id="compare">Four views of the same market</h2>
        {study && (
          <div className={s.switches}>
            <Options
              label="Target"
              choices={{ consensus: "Consensus", coinbase: "Coinbase" }}
              value={target}
              onChange={setTarget}
            />
            <Options
              label="Horizon"
              choices={{ 1: "1 s", 5: "5 s", 30: "30 s" }}
              value={horizon}
              onChange={setHorizon}
            />
          </div>
        )}
        <p className={s.target} role="status">
          {study ? (
            <>
              {period === "second"
                ? "Later period · Descriptive"
                : fixedTarget
                  ? "Primary"
                  : "Descriptive four-cell comparison"}{" "}
              · {count(study.scored[horizon])} matched forecasts per model.{" "}
            </>
          ) : (
            "The five-second forecast is the focus. "
          )}
          {target === "consensus"
            ? "Consensus tracks the change in the median log midpoint across Coinbase, Kraken and Bitstamp."
            : "Coinbase tracks the change in its own log midpoint over the same timestamps."}{" "}
          This price proxy cannot establish fundamental value.
        </p>
        <div className={s.panel}>
          <div className={s.choices} role="group" aria-label="Select an effect">
            {effects.map((e, i) => (
              <button
                key={e.key}
                type="button"
                aria-pressed={i === index}
                onClick={() => setIndex(i)}
              >
                {e.name} <span>{formula(e.pair)}</span>
              </button>
            ))}
          </div>
          <div className={s.matrix}>
            {Object.entries(cells).map(([letter, [input, model]]) => (
              <div
                key={letter}
                data-cell={letter}
                data-active={effect.pair.includes(letter)}
              >
                <span>{letter}</span>
                <div>
                  {input}
                  <small>{model}</small>
                </div>
                {scores && <strong>{number(scores[letter].mse_bp2)}</strong>}
              </div>
            ))}
          </div>
          <div
            className={s.readout}
            aria-live="polite"
            data-effect={effect.key}
          >
            <div>{formula(effect.pair)}</div>
            {scores && (
              <strong>
                {number(
                  test ? test.mean : difference(scores, effect.pair),
                  true,
                )}{" "}
                bp²
              </strong>
            )}
            <p>{effect.explanation}</p>
            {test ? (
              <p>
                Pointwise 95% interval {interval(test)}. With 120 s blocks and
                correction across 23 tests · {finding(test)}
              </p>
            ) : (
              study && (
                <p>
                  This comparison is descriptive. Choose five-second consensus
                  for paired tests.
                </p>
              )
            )}
          </div>
        </div>
        <p className={s.note}>
          Cells show{" "}
          {study
            ? "mean squared error in squared log basis points (bp²). Lower is better."
            : "the inputs and regression used for each forecast."}{" "}
          A positive difference favors the added ingredient.{" "}
          {study &&
            "A dash means unavailable. Differences use unrounded losses."}
        </p>
        <details>
          <summary>What varies between the four cells?</summary>
          <p>
            Prices include each venue’s distance from the median, five recent
            one-second returns and codes for direction and relative price.
            Market data add order-book depth, imbalance, quote activity, trades
            and timing. Both tiers use the same receipt clock and quality
            checks.
          </p>
          <p>
            Ridge fits a linear prediction with a fixed penalty. G summarizes
            how earlier signals predict the next move. T encodes centered
            interactions. Training removes linear duplicates. B derives G and T
            from prices. D uses both price and market inputs. The interaction
            measures the change in the feature gain as the inputs expand.
          </p>
          <p>
            The models train on an earlier session and use one common set of
            observations per horizon in the new session. One- and 30-second
            horizons and a separate Coinbase target provide context. Forecast
            improvement alone cannot establish a price for a feed.
          </p>
        </details>
      </section>
      {study && scores && (
        <>
          <Coverage study={study} horizon={horizon} />
          {fixedTarget && <Decisions study={study} period={period} />}
          <Benchmarks
            scores={scores}
            reference={study.winners[horizon]}
            selection={selection}
          />
          {target === "consensus" && (
            <Evidence
              study={study}
              period={period}
              horizon={horizon}
              block={block}
              setBlock={setBlock}
            />
          )}
          <section className={s.section} aria-labelledby="diagnostics">
            <div className={s.kicker}>
              {periodNames[period]} · Fixed five-second comparisons
            </div>
            <h2 id="diagnostics">From inputs to execution</h2>
            <Attribution study={study} />
            <Paper study={study} />
          </section>
        </>
      )}
    </>
  );
}
