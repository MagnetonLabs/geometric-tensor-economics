"use client";

import { type ReactNode, useRef, useState } from "react";
import { ArrowUpRight, ChevronDown, Search, X } from "lucide-react";
import s from "./ProofExplorer.module.css";

type Theorem = {
  id: string;
  name: string;
  file: string;
  line: number;
  href: string;
  summary: ReactNode;
  terms: string;
};
type Group = { title: string; description: string; rows: Theorem[] };

export default function ProofExplorer({ groups }: { groups: Group[] }) {
  const [search, setSearch] = useState("");
  const [topic, setTopic] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const terms = search.toLowerCase().trim().split(/\s+/);
  const filtered = groups
    .filter((g) => !topic || g.title === topic)
    .map((g) => ({
      ...g,
      rows: g.rows.filter((row) => {
        const text = [g.title, row.id, row.file, row.terms]
          .join(" ")
          .toLowerCase();
        return terms.every((term) => text.includes(term));
      }),
    }))
    .filter((g) => g.rows.length);
  const count = filtered.reduce((total, group) => total + group.rows.length, 0);

  return (
    <>
      <div className={s.toolbar} role="search" aria-label="Lean theorems">
        <div className={s.search}>
          <Search size={18} aria-hidden="true" />
          <input
            type="search"
            ref={input}
            placeholder="Search names or statements"
            aria-label="Search theorem names or statements"
            value={search}
            onChange={(event) => setSearch(event.currentTarget.value)}
          />
          {search && (
            <button
              aria-label="Clear search"
              onClick={() => {
                setSearch("");
                input.current?.focus();
              }}
            >
              <X size={18} aria-hidden="true" />
            </button>
          )}
        </div>
        <div className={s.filter}>
          <select
            aria-label="Filter by topic"
            value={topic}
            onChange={(event) => setTopic(event.currentTarget.value)}
          >
            <option value="">All topics</option>
            {groups.map((g) => (
              <option key={g.title}>{g.title}</option>
            ))}
          </select>
          <ChevronDown size={17} aria-hidden="true" />
        </div>
        <span role="status">
          {count} {count === 1 ? "theorem" : "theorems"}
        </span>
      </div>
      {!count && (
        <div className={s.empty}>
          <p>No theorem matches these filters.</p>
          <button
            onClick={() => {
              setTopic("");
              setSearch("");
              input.current?.focus();
            }}
          >
            Reset filters
          </button>
        </div>
      )}
      {filtered.map((group) => (
        <section key={group.title} className={s.group}>
          <div>
            <h2>{group.title}</h2>
            <p>{group.description}</p>
          </div>
          <ul>
            {group.rows.map((row) => (
              // Strip only the common root to preserve existing GTE anchors.
              <li key={row.id} id={row.id.replace(/^GTE\./, "")}>
                <h3>
                  <code>{row.name}</code>
                </h3>
                <p>{row.summary}</p>
                <a
                  href={row.href}
                  aria-label={row.file + " line " + row.line + " · " + row.name}
                >
                  {row.file} <span>line {row.line}</span>{" "}
                  <ArrowUpRight size={15} aria-hidden="true" />
                </a>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </>
  );
}
