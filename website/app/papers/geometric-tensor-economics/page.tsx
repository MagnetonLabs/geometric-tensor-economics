import { readFileSync } from "node:fs";
import { join } from "node:path";
import Reader from "../../../components/Reader";
import papers from "../../../generated/papers.json";
import { meta, paperUrl } from "../../../lib/site";

const [paper] = papers;

export const metadata = meta(
  paper.title,
  "A model of how dealers respond to shared information, with mathematical results and a test on hourly Bitcoin prices across three exchanges.",
  paperUrl,
  "paper",
  true,
);

export default function Paper() {
  const html = readFileSync(
    join(process.cwd(), "generated", "paper.html"),
    "utf8",
  );
  return (
    <Reader
      title={paper.title}
      by={paper.author + " · YonedaAI Research · Magneton Labs"}
      paper={paper}
      html={html}
    />
  );
}
