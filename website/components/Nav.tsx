"use client";
import { useState, useRef } from "react";
import { usePathname } from "next/navigation";
import { ArrowUpRight, Menu, X } from "lucide-react";
import { paperUrl, blogUrl, repo } from "../lib/site";
import Brand from "./Brand";
export default function Nav() {
  const [open, setOpen] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  const path = usePathname();
  const links = [
    ["Overview", "/"],
    ["Paper", paperUrl],
    ["Blog", blogUrl],
    ["Experiments", "/experiments/"],
    ["Information", "/information/"],
    ["Sources", "/sources/"],
    ["Proofs", "/proofs/"],
    ["GTE-ADE", "/engine/"],
  ];
  return (
    <header
      className="mast"
      onKeyDown={(e) => {
        if (e.key === "Escape" && open) {
          setOpen(false);
          toggle.current?.focus();
        }
      }}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null))
          setOpen(false);
      }}
    >
      <div className="wrap navrow">
        <Brand />
        <button
          className="nav-toggle"
          ref={toggle}
          aria-expanded={open}
          aria-label={open ? "Close menu" : "Open menu"}
          aria-controls="mainnav"
          onClick={() => setOpen(!open)}
        >
          {open ? <X /> : <Menu />}
        </button>
        <nav id="mainnav" aria-label="Main" className={open ? "open" : ""}>
          {links.map(([title, href]) => (
            <a
              key={href}
              aria-current={
                path.replace(/\/$/, "") === href.replace(/\/$/, "")
                  ? "page"
                  : undefined
              }
              href={href}
            >
              {title}
            </a>
          ))}
          <a className="github" href={repo}>
            GitHub <ArrowUpRight size={16} />
          </a>
        </nav>
      </div>
    </header>
  );
}
