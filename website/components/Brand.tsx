export default function Brand() {
  return (
    <a
      className="brand"
      href="/"
      aria-label="YonedaAI Research, Geometric Tensor Economics home"
    >
      <svg
        viewBox="0 0 40 40"
        width="36"
        height="36"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.55"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <path d="M20 2 37 12v16L20 38 3 28V12Z M3 12l17 10 17-10M20 38V22" />
        <path d="M3 28 20 2l17 26H3ZM3 12l17 26 17-26H3Z" />
      </svg>
      <span>YonedaAI</span>
      <span className="subbrand">Research</span>
    </a>
  );
}
