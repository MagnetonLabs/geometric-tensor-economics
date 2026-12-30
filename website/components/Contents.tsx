"use client";

import { useEffect, useRef, useState } from "react";
import { ArrowUp, ChevronDown, List } from "lucide-react";
import s from "./Reader.module.css";

export type Section = {
  id: string;
  number: string;
  name: string;
  sub: boolean;
};

export default function Contents({ sections }: { sections: Section[] }) {
  const [active, setActive] = useState("start");
  const list = useRef<HTMLOListElement>(null);

  useEffect(() => {
    const article = document.getElementById("article-text")!;
    const headings = sections.map((section) =>
      document.getElementById(section.id)!,
    );
    const scrollables = article.querySelectorAll<HTMLElement>(
      ".math, pre, .table-scroll",
    );
    let pending = 0;
    const update = () => {
      pending = 0;
      let id = "start";
      // Account for the sticky mobile menu without advancing straight to
      // a subsection that immediately follows its parent heading.
      const threshold = window.matchMedia("(max-width: 900px)").matches
        ? 120
        : 74;
      for (const heading of headings) {
        if (heading.getBoundingClientRect().top > threshold) break;
        id = heading.id;
      }
      if (article.getBoundingClientRect().bottom <= innerHeight)
        id = sections.at(-1)!.id;
      setActive(id);
    };
    const schedule = () => {
      if (!pending) pending = requestAnimationFrame(update);
    };
    // Keep long math, code and data accessible from a keyboard without
    // adding a tab stop to every inline expression in the article.
    const measure = () => {
      // KaTeX italic glyphs can overhang their inline box by a few pixels.
      const wide = Array.from(
        scrollables,
        (node) =>
          node.scrollWidth - node.clientWidth >
          (node.classList.contains("inline") ? 6 : 1),
      );
      scrollables.forEach((node, i) => {
        node.toggleAttribute("data-wide", wide[i]);
        if (wide[i]) node.tabIndex = 0;
        else node.removeAttribute("tabindex");
      });
      schedule();
    };
    const resize = new ResizeObserver(measure);
    resize.observe(article);
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    update();
    return () => {
      resize.disconnect();
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
      cancelAnimationFrame(pending);
    };
  }, [sections]);

  useEffect(() => {
    const rail = list.current;
    if (!rail || !rail.clientHeight) return;
    const current = rail.querySelector<HTMLElement>(
      '[aria-current="location"]',
    );
    if (!current) {
      rail.scrollTop = 0;
      return;
    }
    const bounds = rail.getBoundingClientRect();
    const row = current.getBoundingClientRect();
    if (row.top < bounds.top || row.bottom > bounds.bottom) {
      rail.scrollTop += row.top - bounds.top - bounds.height / 3;
    }
  }, [active]);

  return (
    <nav className={s.toc} aria-label="Paper contents">
      <div className={s.tocTitle}>
        Contents
        <a href="#start" aria-label="Back to paper title">
          <ArrowUp size={17} aria-hidden="true" />
        </a>
      </div>
      <ol ref={list}>
        {sections.map(({ id, name, number, sub }) => (
          <li key={id} className={sub ? s.sub : undefined}>
            <a
              href={"#" + id}
              aria-current={
                (active === "start" ? sections[0].id : active) === id
                  ? "location"
                  : undefined
              }
            >
              {number && <span>{number} </span>}
              {name}
            </a>
          </li>
        ))}
      </ol>
      <label className={s.jump}>
        <List size={17} aria-hidden="true" />
        <select
          value={active}
          aria-label="Jump to a section"
          onChange={(event) => {
            const id = event.currentTarget.value;
            window.location.hash = id;
            document.getElementById(id)?.focus({ preventScroll: true });
          }}
        >
          <option value="start">Paper contents</option>
          {sections.map(({ id, name, number }) => (
            <option key={id} value={id}>
              {number ? number + " " : ""}
              {name}
            </option>
          ))}
        </select>
        <ChevronDown size={18} aria-hidden="true" />
      </label>
    </nav>
  );
}
