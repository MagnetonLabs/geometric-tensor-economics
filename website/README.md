# Geometric Tensor Economics research site

[Public site](https://geometric-tensor-economics.vercel.app/) · [Original paper](../paper/main.pdf) · [Companion essay](../docs/gte-price-discovery.md)

This is a static Next.js export. It reads the archived LaTeX, BibTeX, PDF, essay, Lean sources and aggregate experiment files from this repository. No API tokens, event recordings, paid feeds or running dashboard are needed. Browsing the site submits no trades.

Use Node 24, npm, Pandoc 3.15, Poppler (pdftoppm), Python 3.12 or 3.13 and a Chromium browser. The [CI job](../.github/workflows/website.yml) pins the Linux Pandoc download and checks its digest. From this directory run

```sh
npm ci
npm run build
python3 -m http.server 8794 --bind 127.0.0.1 --directory out
```

In another terminal, from the same directory

```sh
npx --no-install playwright install chromium
npm run check
CHECK_URL=https://geometric-tensor-economics.vercel.app npm run check
```

The checks cover the PDF hash, bibliography, cross-references, heading and environment counts, math, figures, accessibility rules, keyboard operation and experiment controls. The PDF remains authoritative. The bibliography order comes from the archived plainnat auxiliary file. The HTML version converts the text with Pandoc and renders equations with KaTeX. One TikZ diagram has a hand-authored SVG equivalent. Scientific revisions belong on a separate route.

## Information study

`/information/` tracks the primary evaluation and a later descriptive stress test. A missing `report.json` under `benchmarks/v2/first/` or `benchmarks/v2/second/` leaves that period pending. The page never fills the gap with simulated results. An isolated rehearsal bearing a `SYNTHETIC_ONLY` file or a development name starting with `simulation_` carries a visible warning.

The static build and browser checks verify both seals against the [repeat commitment](../experiments/v2-repeat.md) when both are present. For each available report, they run `python3 -m experiments.public_check --run first` or the equivalent for `second` and project selected fields from the matching snapshot. A failed check stops the build. With both reports present, `experiments.v2_repeat.compare` must also pass against the displayed SHA-256 digests. The comparison keeps the two periods’ tests separate.

The follow-up working paper is a separate download. Drafts are excluded. A `paper/v2/publication.json` enables the link only when `python3 -m experiments.paper_release --check` at the repository root verifies the saved PDF, TeX, bibliography and comparison digests and regenerates matching tables from both market reports. Verify before recompiling, since TeX can change PDF metadata. The file record checks identity, without authenticating authorship or proving the PDF was computed from those sources. The browser suite compares the downloaded bytes at both PDF addresses and requires a 404 for an unreleased revision.

Use the same revision and public aggregates when testing a deployed site. These checks cover design and aggregate consistency. They cannot independently replay the measurements. They require no credentials or raw observations.

Only serve the contents of the generated **out** directory. Keep trailing slashes, resolve directory indexes and use 404.html for missing pages. Never publish the repository root or local monitoring services.
