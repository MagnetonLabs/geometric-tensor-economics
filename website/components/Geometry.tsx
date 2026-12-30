"use client";
import { useState } from "react";
import { RotateCcw } from "lucide-react";
import { cost, point, half, share } from "../lib/geometry.mjs";

function Node({
  label,
  p,
  active = false,
}: {
  label: string;
  p: [number, number];
  active?: boolean;
}) {
  const dx = active ? 20 : 0,
    dy = active ? 9 : -23;
  return (
    <g transform={"translate(" + p.join(" ") + ")"}>
      <circle r="38" fill={active ? "url(#mint)" : "url(#light)"} />
      <circle
        r="11"
        fill="#141614"
        stroke={active ? "#98e1d0" : "#ffbb82"}
        strokeWidth="1.5"
      />
      <circle r="6" fill={active ? "#98e1d0" : "#ffd6ad"} />
      <text
        x={dx}
        y={dy}
        textAnchor={active ? "start" : "middle"}
        fill={active ? "#a3eee0" : "#f8ebd6"}
        fontWeight="650"
        stroke="#121514"
        strokeWidth="6"
        paintOrder="stroke"
      >
        {label}
      </text>
    </g>
  );
}
export default function Geometry() {
  const [offset, setOffset] = useState(28);
  const y = offset / 100;
  const a = point(-half, 0),
    b = point(half, 0),
    c = point(0, y);
  const weight = (100 * share(0, y)).toFixed(1) + "%";
  return (
    <figure
      className="visual"
      aria-label="Interactive illustration of geometric pricing"
    >
      <svg
        viewBox="0 0 720 450"
        role="img"
        aria-label={
          "Illustrative model surface. Kraken takes " +
          weight +
          " of the log price gap with Coinbase and Bitstamp."
        }
      >
        <defs>
          {["#f89e60", "#78ffe6"].map((color, i) => (
            <radialGradient key={color} id={i ? "mint" : "light"}>
              <stop stopColor={color} stopOpacity=".65" />
              <stop offset="1" stopColor={color} stopOpacity="0" />
            </radialGradient>
          ))}
        </defs>
        <image href="/images/grid.webp" width="720" height="450" />
        <path
          d={"M" + a + "L" + b + "L" + c + "Z"}
          stroke="#ffd7ae"
          strokeWidth="2.2"
          fill="#fdae71"
          fillOpacity=".13"
        />
        <Node p={a} label="Coinbase" />
        <Node p={b} label="Bitstamp" />
        <Node p={c} label="Kraken" active />
      </svg>
      <figcaption>
        <div className="rangeText">
          <label htmlFor="distance">Move Kraken</label>
          <span>
            Copy cost <b>{cost(0, y).toFixed(3)}</b>
          </span>
          <span>
            Gap closed <b>{weight}</b>
          </span>
          <button aria-label="Reset distance" onClick={() => setOffset(28)}>
            <RotateCcw size={15} />
          </button>
        </div>
        <input
          type="range"
          min="0"
          max="50"
          value={offset}
          onChange={(e) => setOffset(Number(e.target.value))}
          id="distance"
          aria-valuetext={
            "Distance from the source line " +
            y.toFixed(2) +
            ", model closes " +
            weight +
            " of the gap"
          }
        />
        <p>
          The surface shows the model’s response at each hypothetical location.
        </p>
      </figcaption>
    </figure>
  );
}
