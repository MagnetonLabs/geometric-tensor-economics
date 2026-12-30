// Two sources fixed at (+/- half, 0). The surface height is the model's
// outside weight for target (x, y) using ordinary Euclidean distances.
export const half = 0.28;
export const cost = (x, y) =>
  Math.max(0, (Math.hypot(x - half, y) + Math.hypot(x + half, y)) / 2 - half);
export const share = (x, y) => 1 / (1 + Math.exp(8 * cost(x, y)));
export const point = (x, y) => [
  360 + 424 * x + 190 * y,
  303 - 112 * x + 120 * y - 373 * share(x, y),
];
