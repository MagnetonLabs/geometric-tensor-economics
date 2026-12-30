"use client";

import { useState } from "react";
import { ArrowUpRight } from "lucide-react";
import { repo } from "../lib/site";
import type { Endpoints } from "./EndpointExplorer";
import s from "./InformationExplorer.module.css";
import q from "./QualityExplorer.module.css";

type Group = {
  n: number;
  flat: number;
  mean_abs_bp: number | null;
  depth_gain_bp2: number | null;
};

type Arrival = {
  eligible: number;
  both: number;
  censored: number;
};

export type Quality = {
  endpoints: Endpoints;
  selection: Record<string, Record<string, Group>>;
  delivery: {
    cohorts: Record<string, Record<string, Arrival>>;
    final_page_within_second: number;
    comparable_s: number;
    different_s: number;
    median_bp: number;
  };
};

const populations = [
  ["common", "All books usable"],
  ["interrupted_peers_only", "Peer interruption"],
  ["coinbase_observable", "Combined"],
];
const deliveries = [
  ["matched", "Matched interior"],
  ["seen", "All first receipts"],
  ["earlier", "Before final page"],
];
const deadlines = [
  ["0", "Now"],
  ["250", "250 ms"],
  ["1000", "1 sec"],
  ["5000", "5 sec"],
  ["30000", "30 sec"],
];

const integer = (x: number) => x.toLocaleString("en-US");
function gain(x: number | null) {
  if (x === null) return "—";
  return (x > 0 ? "+" : x < 0 ? "−" : "") + Math.abs(x).toFixed(4);
}

function Bar({ value }: { value: number }) {
  return (
    <span className={q.scale} aria-hidden>
      <i style={{ width: 100 * value + "%" }} />
    </span>
  );
}

export default function QualityExplorer({ evidence }: { evidence: Quality }) {
  const [h, selectH] = useState("5");
  const [lag, selectLag] = useState("1000");
  const { delivery, selection } = evidence;
  const { cohorts } = delivery;
  const observed = selection[h];
  const max = Math.max(
    ...Object.values(observed).map((p) => p.mean_abs_bp ?? 0),
  );
  return (
    <section
      id="measurement"
      className={s.section}
      aria-labelledby="measurement-title"
    >
      <div className={s.kicker}>Measurement checks · Development</div>
      <h2 id="measurement-title">What reached us in time?</h2>
      <p>
        Even with the same prices, our answer depends on which observations
        arrived in time and which intervals we kept. These two checks use
        separate BTC/USD recordings. The comparisons below are exploratory.
      </p>
      <div className={q.checks}>
        <article className={q.card}>
          <div className={s.kicker}>01 · Development sample</div>
          <h3>Which moves get counted?</h3>
          <p>
            Compare Coinbase moves when both other books passed the checks, when
            one failed and across all observable Coinbase paths.
          </p>
          <div
            className={s.options}
            role="group"
            aria-label="Coinbase observation horizon"
          >
            {["1", "5", "30"].map((x) => (
              <button
                type="button"
                key={x}
                aria-pressed={h === x}
                onClick={() => selectH(x)}
              >
                {x} {x === "1" ? "second" : "seconds"}
              </button>
            ))}
          </div>
          <div aria-live="polite" aria-atomic="true" data-horizon-check={h}>
            <div className={q.key}>Mean absolute move · log basis points</div>
            {populations.map(([key, label]) => {
              const p = observed[key];
              return (
                <div key={key} data-group={key} className={q.entry}>
                  <div>
                    <span>{label}</span>
                    <strong>{p.mean_abs_bp?.toFixed(3) ?? "—"}</strong>
                  </div>
                  <Bar value={max ? (p.mean_abs_bp ?? 0) / max : 0} />
                  <small>
                    {integer(p.n)} paths · {integer(p.flat)} flat · Depth gain{" "}
                    {gain(p.depth_gain_bp2)} bp²
                  </small>
                </div>
              );
            })}
          </div>
          <p className={s.note}>
            Positive depth gain means that adding liquidity reduced squared
            error. Each bar uses the original Coinbase forecasts and a complete
            Coinbase record. Missing three-venue medians remain unknown.
          </p>
          <a
            className="textlink"
            href={
              repo +
              "/blob/main/docs/information-quality.md#the-coinbase-paths-we-can-recover"
            }
          >
            Inspect the selection check <ArrowUpRight aria-hidden />
          </a>
        </article>
        <article className={q.card}>
          <div className={s.kicker}>02 · Three-minute recording</div>
          <h3>One trade, two delivery times</h3>
          <p>
            Coinbase sent trades over a socket and through a page polled every
            three seconds. How often had both copies arrived this long after the
            first?
          </p>
          <div
            className={s.options}
            role="group"
            aria-label="Time since first receipt"
          >
            {deadlines.map(([key, label]) => (
              <button
                type="button"
                key={key}
                aria-pressed={lag === key}
                onClick={() => selectLag(key)}
              >
                {label}
              </button>
            ))}
          </div>
          <div aria-live="polite" aria-atomic="true" data-deadline-check={lag}>
            <div className={q.key}>Share with both copies · 0 to 100%</div>
            {deliveries.map(([key, label]) => {
              const { eligible, both, censored } = cohorts[key][lag];
              const value = eligible ? both / eligible : 0;
              return (
                <div key={key} data-arrival={key} className={q.entry}>
                  <div>
                    <span>{label}</span>
                    <strong>
                      {eligible ? (100 * value).toFixed(1) + "%" : "—"}
                    </strong>
                  </div>
                  <Bar value={value} />
                  <small>
                    {integer(both)} of {integer(eligible)} IDs ·{" "}
                    {integer(censored)} past cutoff
                  </small>
                </div>
              );
            })}
          </div>
          <p className={s.note}>
            The first group requires an eventual match. The second includes
            every ID first seen after setup. The third ends the deadline window
            before the last response, which supplied{" "}
            {integer(delivery.final_page_within_second)} of{" "}
            {integer(cohorts.seen["1000"].both)} second copies received within a
            second.
          </p>
          <a
            className="textlink"
            href={repo + "/blob/main/docs/delivery-deadlines.md"}
          >
            Inspect both clocks <ArrowUpRight aria-hidden />
          </a>
        </article>
      </div>
      <p className={q.finding}>
        Across {Number(delivery.comparable_s.toFixed(3))} seconds the two paths
        displayed different last-trade prices for{" "}
        <strong>{delivery.different_s.toFixed(3)} seconds</strong>. The median
        absolute gap over time was {delivery.median_bp.toFixed(3)} bp. Both
        prices describe past trades on one exchange. Neither was an offer to
        trade.
      </p>
    </section>
  );
}
