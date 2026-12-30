import parse, { Element, domToReact, type DOMNode } from "html-react-parser";
import { ArrowRight, ArrowUpRight, FileText, Link2 } from "lucide-react";
import "katex/dist/katex.min.css";
import { alpha, blogUrl, paperUrl, pdf, repo } from "../lib/site";
import Contents, { type Section } from "./Contents";
import s from "./Reader.module.css";

type Props = {
  title: string;
  by: string;
  html: string;
  paper?: { category: string; pages: number };
};

export default function Reader({ title, by, html, paper }: Props) {
  // Parse the sanitized build artifact on the server. Only the section
  // metadata needs to reach the client component for scroll tracking.
  const sections: Section[] = [];
  const subtitle = paper ? title.indexOf(": ") + 2 : 0;
  const content = parse(html, {
    replace(node) {
      if (!(node instanceof Element)) return;
      const { id, src, alt, width, height } = node.attribs;
      if (node.name === "img") {
        return (
          <a className={s.image} href={src} title="Open full-size figure">
            <img
              src={src}
              alt={alt}
              width={width ?? 1728}
              height={height ?? 927}
              loading="lazy"
            />
          </a>
        );
      }
      if (id && (node.name === "h2" || node.name === "h3")) {
        const Heading = node.name;
        const number = paper ? (node.attribs["data-number"] ?? "") : "";
        const name = node.attribs["data-label"] ?? "References";
        if (paper) sections.push({ id, number, name, sub: Heading === "h3" });
        return (
          <Heading id={id} tabIndex={-1}>
            <a href={"#" + id}>
              {number && <span className={s.num}>{number} </span>}
              {domToReact(node.children as DOMNode[])}
              <Link2 className={s.permalink} size={18} aria-hidden="true" />
            </a>
          </Heading>
        );
      }
    },
  });

  return (
    <article
      id="start"
      className={"wrap " + s.reader + " " + (paper ? s.paper : s.blog)}
    >
      <header className={s.head}>
        <div className={s.kicker}>
          {paper ? (
            <>
              Research paper{" "}
              <span>
                {paper.category} · {paper.pages} pages
              </span>
            </>
          ) : (
            "Research blog"
          )}
        </div>
        <h1>
          {subtitle > 1 ? (
            <>
              {title.slice(0, subtitle)}
              <span>{title.slice(subtitle)}</span>
            </>
          ) : (
            title
          )}
        </h1>
        <div className={s.details}>
          <p>{by}</p>
          {paper && (
            <nav aria-label="Paper resources">
              <a href={pdf}>
                <FileText size={16} aria-hidden="true" /> Print PDF
              </a>
              <a href={alpha}>
                alphaXiv <ArrowUpRight size={15} aria-hidden="true" />
              </a>
              <a href={repo + "/tree/main/paper"}>
                GitHub <ArrowUpRight size={15} aria-hidden="true" />
              </a>
            </nav>
          )}
        </div>
      </header>
      <div className={s.layout}>
        {paper && <Contents sections={sections} />}
        <div className={s.column}>
          <div className={s.prose} id="article-text">
            {content}
          </div>
          <nav className={s.next} aria-label="Related reading">
            <a href={paper ? blogUrl : paperUrl}>
              {paper ? "Read the blog" : "Read the full paper"}{" "}
              <ArrowRight size={17} aria-hidden="true" />
            </a>
            <a href="/experiments/">
              Explore the results <ArrowRight size={17} aria-hidden="true" />
            </a>
          </nav>
        </div>
      </div>
    </article>
  );
}
