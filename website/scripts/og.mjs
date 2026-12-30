import { mkdirSync } from "node:fs";
import sharp from "sharp";
import "./grid.mjs";
const titles = {
  home: ["GEOMETRIC TENSOR ECONOMICS", "Geometric", "Tensor Economics"],
  paper: ["RESEARCH PAPER", "Geometric", "Tensor Economics"],
  blog: [
    "COMPANION ESSAY",
    "Can Information Geometry",
    "Explain Bitcoin Price Discovery?",
  ],
  experiments: ["INTERACTIVE RESULTS", "Seven windows.", "274 forecasts."],
  proofs: ["FORMAL PROOFS", "What did", "Lean prove?"],
  engine: ["MAGNETON LABS  /  GTE-ADE", "Alpha Discovery", "Engine"],
  sources: ["INFORMATION QUALITY", "Where the", "data come from"],
  information: ["RESEARCH UPDATE", "What is a", "signal worth?"],
};
mkdirSync("public/images/og", { recursive: true });
const grid = await sharp("public/images/grid.webp")
  .resize(740)
  .png()
  .toBuffer();
for (const [key, [header, a, b]] of Object.entries(titles)) {
  const sz = key === "blog" ? 54 : 82;
  const svg =
    '<svg width="1200" height="630" xmlns="http://www.w3.org/2000/svg">' +
    '<rect width="1200" height="630" fill="#121514"/><image href="data:image/png;base64,' +
    grid.toString("base64") +
    '" x="570" y="80" width="740" height="463"/>' +
    '<path d="M64 106H1136" stroke="#474a46" stroke-width="1"/><g font-family="Arial,sans-serif" fill="#f2ede3"><text x="64" y="72" font-weight="bold" font-size="27">YonedaAI Research</text>' +
    '<text x="64" y="218" font-size="18" fill="#f2ad79" letter-spacing="3">' +
    header +
    "</text>" +
    '<g font-family="Georgia,serif" font-size="' +
    sz +
    '"><text x="64" y="326">' +
    a +
    '</text><text x="64" y="419">' +
    b +
    "</text></g>" +
    '<text x="64" y="548" font-size="22" fill="#cccfc9">Matthew Long     ·     Magneton Labs</text></g></svg>';
  await sharp(Buffer.from(svg))
    .png()
    .toFile("public/images/og/" + key + ".png");
}
