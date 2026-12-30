import { ArrowRight, ArrowUpRight } from "lucide-react";
import Experiment from "../../components/Experiment";
import { meta, repo } from "../../lib/site";
export const metadata = meta(
  "Experiments · Geometric Tensor Economics",
  "Explore 274 forecasts across seven test windows. Change the cost per trade and compare all eleven models.",
  "/experiments/",
  "experiments",
);
export default function Page() {
  return (
    <div className="wrap">
      <div className="heading">
        <div className="eyebrow">
          December 2026 <span /> BTC/USD
        </div>
        <h1>Experiments</h1>
        <p>
          Explore all 274 out-of-sample forecasts from the paper. Change the
          test windows or the fee assumption to see which conclusions hold up.
        </p>
      </div>
      <Experiment />
      <div className="actions" style={{ marginTop: 40, gap: 28 }}>
        <a href={repo + "/tree/main/benchmarks"} className="textlink">
          Benchmark files <ArrowUpRight />
        </a>
        <a href="/engine/" className="textlink">
          How the engine works <ArrowRight />
        </a>
      </div>
    </div>
  );
}
