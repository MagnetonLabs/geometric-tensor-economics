"use client";

import { useState } from "react";
import { ArrowUpRight } from "lucide-react";
import { repo } from "../lib/site";
import s from "./InformationExplorer.module.css";
import q from "./EndpointExplorer.module.css";

type Effect = {
  common: number;
  observed: number;
  lower: number;
  upper: number;
};
export type Endpoints = Record<
  string,
  {
    common: number;
    observed: number;
    n: number;
    partial: number;
    comparisons: Record<string, Effect>;
  }
>;

const names = {
  liquidity: "Prices → prices plus liquidity",
  liquidity_vs_zero: "No change → prices plus liquidity",
  liquidity_vs_imbalance: "Imbalance → prices plus liquidity",
  data_simple: "A → C · add market observations",
  data_advanced: "B → D · add market observations",
  representation_prices: "A → B · encode prices",
  representation_rich: "C → D · encode rich inputs",
  interaction: "Interaction · change in encoding gain",
  combined: "Ordinary ridge → Full GTE",
  tensor: "Geometry only → Full GTE",
  geometry: "Tensor only → Full GTE",
  trees: "Ordinary trees → augmented trees",
  full_vs_zero: "No change → Full GTE",
  full_vs_imbalance: "Imbalance → Full GTE",
};
const fmt = (x: number) =>
  (x < 0 ? "−" : x > 0 ? "+" : "") +
  (x !== 0 && Math.abs(x) < 0.000005
    ? Math.abs(x).toExponential(2)
    : Math.abs(x).toFixed(5));
const count = (x: number) => x.toLocaleString("en-US");

export default function EndpointExplorer({ data }: { data: Endpoints }) {
  const [method, choose] = useState("liquidity");
  const [h, setH] = useState("5");
  const row = data[h];
  const value = row.comparisons[method];
  const { common, observed, lower, upper } = value;
  const from = Math.min(0, common, observed, lower);
  const to = Math.max(0, common, observed, upper);
  const pos = (x: number) =>
    to === from ? 50 : 5 + (90 * (x - from)) / (to - from);
  const records = [
    { name: "Uninterrupted paths", n: row.common, lo: common, hi: common },
    {
      name: "All three end quotes",
      n: row.observed,
      lo: observed,
      hi: observed,
    },
    { name: "At least two end quotes", n: row.n, lo: lower, hi: upper },
  ];
  const flip = (lower > 0 && common < 0) || (upper < 0 && common > 0);
  const interpretation =
    lower === 0 && upper === 0
      ? "The difference is zero throughout."
      : lower <= 0 && upper >= 0
        ? "The range includes zero."
        : flip
          ? "The sign reverses however we complete the missing quotes."
          : common === 0
            ? "The common estimate was zero."
            : "The sign stays the same for all possible missing quotes.";
  return (
    <section
      className={s.section}
      id="missing-quotes"
      aria-labelledby="bounds-heading"
    >
      <div className={s.kicker}>Development · Three-venue median</div>
      <h2 id="bounds-heading">Could a missing quote change the result?</h2>
      <p>
        Keep every forecast fixed. If one quote is missing, the median must
        still sit between the two surviving quotes. Compare the original score
        with the range of scores consistent with those observations.
      </p>
      <div className={q.controls}>
        <label className={q.comparison}>
          Forecast comparison
          <select value={method} onChange={(e) => choose(e.target.value)}>
            {Object.entries(names).map(([key, label]) => (
              <option value={key} key={key}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <div
          role="group"
          aria-label="Median endpoint horizon"
          className={s.options}
        >
          {["1", "5", "30"].map((t) => (
            <button
              type="button"
              key={t}
              aria-pressed={h === t}
              onClick={() => setH(t)}
            >
              {t} {t === "1" ? "second" : "seconds"}
            </button>
          ))}
        </div>
      </div>
      <figure
        className={q.plot}
        data-endpoint-comparison={method}
        data-seconds={h}
        aria-live="polite"
        aria-atomic="true"
      >
        <figcaption>
          <span>
            {method === "interaction"
              ? "Change in encoding gain"
              : "Reduction in mean squared error"}{" "}
            · bp²
          </span>
          <small>Dashed line = zero</small>
        </figcaption>
        {records.map(({ name, n, lo, hi }, index) => (
          <div className={q.row} key={name}>
            <div>
              {name}
              <small>{count(n)} forecasts</small>
            </div>
            <div className={q.axis} aria-hidden>
              <i className={q.zero} style={{ left: pos(0) + "%" }} />
              {index === 2 ? (
                <i
                  className={q.range}
                  style={{
                    left: pos(lo) + "%",
                    width: pos(hi) - pos(lo) + "%",
                  }}
                />
              ) : (
                <i className={q.point} style={{ left: pos(lo) + "%" }} />
              )}
            </div>
            <strong>
              {index === 2 ? fmt(lo) + " to " + fmt(hi) : fmt(lo)}
            </strong>
          </div>
        ))}
        <p>
          <b>{interpretation}</b> The second row adds{" "}
          {count(row.observed - row.common)} forecasts with an interruption and
          a visible endpoint. The last row adds {count(row.partial)} with one
          end quote missing.
        </p>
      </figure>
      <p>
        {method === "interaction"
          ? "Positive means encoding helps more, or hurts less, with rich observations."
          : "Positive values favor the second procedure."}{" "}
        The scale adjusts to the comparison. The range shows uncertainty from
        missing quotes alone. It gives no confidence level. We exclude times
        with insufficient history or an endpoint beyond the recording.
      </p>
      <a className="textlink" href={repo + "/blob/main/docs/median-bounds.md"}>
        Inspect the calculation and proofs <ArrowUpRight aria-hidden />
      </a>
    </section>
  );
}
