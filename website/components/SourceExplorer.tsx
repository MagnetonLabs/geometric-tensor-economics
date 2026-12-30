"use client";

import { useRef, useState } from "react";
import {
  ArrowUp,
  ArrowUpRight,
  ChevronDown,
  GitFork,
  Search,
  X,
} from "lucide-react";
import type registry from "../../config/information-sources.json";
import { repo } from "../lib/site";
import s from "./SourceExplorer.module.css";

type Source = (typeof registry.sources)[number];
const statuses: Record<string, string> = {
  archived:
    "Recorded inputs have digests and aggregate results. Exact replay needs the original archive.",
  observed:
    "A provider response was observed. Coverage, timing and completeness depend on the session.",
  tested: "A fixture exercised the adapter. Live access remains unverified.",
  proposed:
    "A candidate for collection. Access and observations remain unverified.",
};

const origins: Record<string, string> = {
  primary: "Primary",
  derived: "Derived",
  distributor: "Distributor",
};

const access: Record<string, string> = {
  public: "Public endpoint",
  identified: "Identification required",
  key: "API key required",
  entitlement: "Entitlement required",
  paper_gateway: "Local paper gateway",
  unverified: "Unverified access",
};

const providers: Record<string, string> = {
  bls: "BLS",
  census: "US Census Bureau",
  cftc: "CFTC",
  cme: "CME",
  finra: "FINRA",
  fred: "FRED",
  french: "Kenneth French",
  gdelt: "GDELT",
  ib: "Interactive Brokers",
  ici: "ICI",
  nist: "NIST",
  sec: "SEC",
};

const lineages: Record<string, string> = {
  "us.equity.returns": "US equity returns",
  "us.issuer.filings": "US issuer filings",
  "macro.agency.release": "Macroeconomic releases",
  "news.publisher.stories": "News stories",
  "us.equity.trades": "US equity trades",
  "us.options.trades": "US options trades",
  "licensed.exchange.prints": "Exchange prints",
  "broker.trade.bars": "Broker bars",
  "us.issuer.earnings": "Corporate earnings",
  "cme.rates.futures": "Policy rate expectations",
  "us.options.quotes": "US option quotes",
  "us.credit.prints": "Credit transactions",
  "us.fund.flows": "US fund flows",
  "us.futures.positions": "Futures positions",
  "us.manufacturing.release": "Manufacturing releases",
  "cme.btc.futures": "Bitcoin futures",
  "observer.host.time": "Observer clock",
};

const pathDescriptions: Record<string, string> = {
  pilot: "Hourly candles for the pilot",
  validation: "Hourly candles for the six-hour test",
  forward: "Hourly candles for forward monitoring",
  flow: "Trade stream for the order book study",
  adapter: "Trade stream for the data adapter",
};

function title(word: string) {
  return word.charAt(0).toUpperCase() + word.slice(1);
}
function provider(row: Source) {
  return providers[row.venue] ?? title(row.venue);
}
function pathName(row: Source) {
  const stage = row.id.split(".")[0];
  if (stage === "v2") return "V2 recorder · " + row.channel;
  return pathDescriptions[stage] ?? row.channel;
}
function lineageName(row: Source) {
  const name = provider(row);
  if (row.lineage === row.venue + ".btcusd.trade") return name + " trades";
  if (row.lineage === row.venue + ".btcusd.book") return name + " order book";
  if (row.lineage === row.venue + ".server.time") return name + " clock";
  if (row.lineage === row.venue + ".status.updates") return name + " notices";
  return lineages[row.lineage] ?? title(row.lineage.replaceAll(".", " "));
}
function count(n: number, unit: string) {
  return n + " " + unit + (n === 1 ? "" : "s");
}

function RecordDetails({ source }: { source: Source }) {
  const r = source;
  return (
    <details className={s.path}>
      <summary>
        <span className={s.identity}>
          <strong>{pathName(r)}</strong>
          <code>{r.id}</code>
        </span>
        <span className={s.origin}>{origins[r.origin]}</span>
        <span className={s.status} data-status={r.status}>
          {title(r.status)}
        </span>
        <ChevronDown size={17} aria-hidden />
      </summary>
      <div className={s.inspector}>
        <p>{statuses[r.status]}</p>
        <dl>
          <dt>Provider</dt>
          <dd>
            {provider(r)} · {r.instrument} · {r.kind}
          </dd>
          {r.channel !== pathName(r) && (
            <>
              <dt>Channel</dt>
              <dd>{r.channel}</dd>
            </>
          )}
          <dt>Coverage</dt>
          <dd>{r.coverage}</dd>
          <dt>Available at</dt>
          <dd>{r.availability}</dd>
          <dt>Identity</dt>
          <dd>{r.identity}</dd>
          <dt>Checks</dt>
          <dd>{r.checks}</dd>
          <dt>Limitations</dt>
          <dd>{r.limitations}</dd>
          <dt>Access</dt>
          <dd>
            {access[r.access]}. {r.restrictions}
          </dd>
          <dt>Acquisition cost</dt>
          <dd>
            {r.cost_usd === null
              ? "Unknown"
              : "USD " + r.cost_usd + " · " + r.cost_basis}
          </dd>
          {r.adapter && (
            <>
              <dt>Adapter</dt>
              <dd>
                <code>{r.adapter}</code>
              </dd>
            </>
          )}
        </dl>
        <div className="actions">
          <a className="textlink" href={r.reference}>
            Provider reference <ArrowUpRight aria-hidden />
          </a>
          {r.evidence && (
            <a className="textlink" href={repo + "/blob/main/" + r.evidence}>
              {r.status === "tested" ? "Fixture tests" : "Project evidence"}{" "}
              <ArrowUpRight aria-hidden />
            </a>
          )}
        </div>
      </div>
    </details>
  );
}

export default function SourceExplorer({ sources }: { sources: Source[] }) {
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState("");
  const [origin, setOrigin] = useState("");
  const [status, setStatus] = useState("");
  const [lineage, setLineage] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const kinds = [...new Set(sources.map((r) => r.kind))].sort();
  const words = query.toLowerCase().trim().split(/\s+/);
  const candidates = sources.filter((r) => {
    if (lineage && r.lineage !== lineage) return false;
    if (kind && r.kind !== kind) return false;
    if (origin && r.origin !== origin) return false;
    const index = [
      r.id,
      r.venue,
      provider(r),
      r.kind,
      r.instrument,
      r.channel,
      pathName(r),
      r.lineage,
      lineageName(r),
      r.adapter,
    ]
      .join(" ")
      .toLowerCase();
    return words.every((word) => index.includes(word));
  });
  const matches = candidates.filter((r) => !status || r.status === status);
  const groups = new Map<string, Source[]>();
  for (const r of matches) {
    if (!groups.has(r.lineage)) groups.set(r.lineage, []);
    groups.get(r.lineage)!.push(r);
  }

  function reset(group = "") {
    setQuery("");
    setOrigin("");
    setKind("");
    setStatus("");
    setLineage(group);
    input.current?.focus();
  }

  return (
    <>
      <div className={s.tools} role="search" aria-label="Information sources">
        <div className={s.filters}>
          <div className={s.search}>
            <Search size={18} aria-hidden />
            <input
              ref={input}
              type="search"
              aria-label="Search providers, paths or instruments"
              id="registry-search"
              placeholder="Search sources or paths"
              value={query}
              onChange={(event) => setQuery(event.currentTarget.value)}
            />
            {query && (
              <button
                type="button"
                onClick={() => {
                  setQuery("");
                  input.current?.focus();
                }}
                aria-label="Clear search"
              >
                <X size={18} aria-hidden />
              </button>
            )}
          </div>
          <select
            aria-label="Filter by data type"
            value={kind}
            onChange={(e) => setKind(e.currentTarget.value)}
          >
            <option value="">All data types</option>
            {kinds.map((k) => (
              <option key={k} value={k}>
                {title(k)}
              </option>
            ))}
          </select>
          <select
            aria-label="Filter by origin"
            value={origin}
            onChange={(e) => setOrigin(e.currentTarget.value)}
          >
            <option value="">All origins</option>
            {Object.entries(origins).map(([k, label]) => (
              <option key={k} value={k}>
                {label}
              </option>
            ))}
          </select>
        </div>
        <div
          className={s.categories}
          role="group"
          aria-label="Filter by evidence"
        >
          {["", ...Object.keys(statuses)].map((value) => (
            <button
              type="button"
              key={value}
              aria-pressed={status === value}
              onClick={() => setStatus(value)}
            >
              {value ? title(value) : "All"}
              <span>
                {value
                  ? candidates.filter((r) => r.status === value).length
                  : candidates.length}
              </span>
            </button>
          ))}
        </div>
        <p className={s.help}>
          {status
            ? statuses[status]
            : "A lineage links paths that may repeat an event. Different lineages can overlap, too."}
        </p>
        {lineage && (
          <button
            type="button"
            className={s.active}
            onClick={() => {
              setLineage("");
              input.current?.focus();
            }}
          >
            <GitFork size={16} aria-hidden /> {lineage}{" "}
            <X size={16} aria-hidden />
            <span className={s.hidden}>Remove lineage filter</span>
          </button>
        )}
        <div className={s.results}>
          <span role="status">
            {count(matches.length, "path")} in {count(groups.size, "lineage")}
          </span>
          {(query || kind || origin || status || lineage) && (
            <button type="button" onClick={() => reset()}>
              Reset filters
            </button>
          )}
        </div>
      </div>
      {matches.length === 0 && (
        <p className={s.empty}>
          No paths match these filters. Try a broader search or reset the
          filters.
        </p>
      )}
      {[...groups].map(([id, paths]) => {
        const total = sources.filter((r) => r.lineage === id).length;
        const hidden = paths.length < total;
        const action = hidden
          ? "Show all " + total + " paths"
          : "Only this lineage";
        return (
          <section
            key={id}
            className={s.group}
            aria-label={lineageName(paths[0])}
          >
            <div className={s.label}>
              <h2>{lineageName(paths[0])}</h2>
              <code>{id}</code>
              {total > 1 && (hidden || groups.size > 1) && (
                <button
                  type="button"
                  onClick={() => reset(id)}
                  aria-label={action + " for " + lineageName(paths[0])}
                >
                  <GitFork size={16} aria-hidden /> {action}
                </button>
              )}
            </div>
            <div>
              {paths.map((r) => (
                <RecordDetails key={r.id} source={r} />
              ))}
            </div>
          </section>
        );
      })}
      {matches.length > 1 && (
        <a className={"textlink " + s.back} href="#registry-search">
          Back to filters <ArrowUp size={17} aria-hidden />
        </a>
      )}
    </>
  );
}
