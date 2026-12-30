# Geometric Tensor Economics research site

[Public site](https://geometric-tensor-economics.vercel.app/) · [Original paper](../paper/main.pdf) · [Companion essay](../docs/gte-price-discovery.md)

This is a static Next.js export. It reads the archived LaTeX, BibTeX, PDF, essay, Lean sources and aggregate experiment files from this repository. No API tokens, event recordings, paid feeds or running dashboard are needed. Browsing the site submits no trades.

Use Node 24, npm, Pandoc 3.15, Poppler (pdftoppm), Python 3 and a Chromium browser. The [CI job](../.github/workflows/website.yml) pins the Linux Pandoc download and checks its digest. From this directory run

~~~sh
npm ci
npm run build
python3 -m http.server 8794 --bind 127.0.0.1 --directory out
~~~

In another terminal, from the same directory

~~~sh
npx --no-install playwright install chromium
npm run check
CHECK_URL=https://geometric-tensor-economics.vercel.app npm run check
~~~

The checks cover the PDF hash, bibliography, cross-references, heading and environment counts, math, figures, accessibility rules, keyboard operation and experiment controls. The PDF remains authoritative. The bibliography order comes from the archived plainnat auxiliary file. The HTML version converts the text with Pandoc and renders equations with KaTeX. One TikZ diagram has a hand-authored SVG equivalent. Scientific revisions belong on a separate route.

Only serve the contents of the generated **out** directory. Keep trailing slashes, resolve directory indexes and use 404.html for missing pages. Never publish the repository root or local monitoring services.
