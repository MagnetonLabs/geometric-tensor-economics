import sharp from "sharp";
import { point } from "../lib/geometry.mjs";
const x = (i) => (i / 86 - 0.5) * 1.35;
const y = (j) => (j / 66 - 0.5) * 1.15;
const edge = (i, j) =>
  point(x(i), y(j))
    .map((c) => c.toFixed(2))
    .join(",");
let surface = "";
for (let j = 0; j <= 66; j++) {
  const across = (k) => Array.from({ length: 87 }, (_, i) => edge(i, k));
  const d = across(j);
  const strength = (0.34 + 0.45 * Math.cos((j / 66 - 0.5) * Math.PI)).toFixed(
    2,
  );
  if (j)
    surface +=
      '<path fill="#1c1b18" d="M' +
      d.join("L") +
      "L" +
      across(j - 1)
        .reverse()
        .join("L") +
      'Z"/>';
  surface +=
    '<g fill="none" stroke="#f7ad70" stroke-width="0.85" stroke-opacity="' +
    strength +
    '">';
  if (j)
    surface +=
      '<path d="' +
      d.map((coord, i) => "M" + edge(i, j - 1) + "L" + coord).join("") +
      '"/>';
  surface += '<path d="M' + d.join("L") + '"/></g>';
}
const svg =
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 450" width="2160" height="1350"><defs><radialGradient id="fade"><stop offset=".46" stop-color="#fff"/><stop offset="1" stop-color="#000"/></radialGradient><mask id="scope"><ellipse cx="360" cy="226" rx="360" ry="225" fill="url(#fade)"/></mask></defs><g mask="url(#scope)">' +
  surface +
  "</g></svg>";
await sharp(Buffer.from(svg))
  .webp({ quality: 94, alphaQuality: 94 })
  .toFile("public/images/grid.webp");
