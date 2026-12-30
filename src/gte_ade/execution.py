"""Paper-only exposure and turnover accounting in units of initial capital."""

from dataclasses import dataclass, field
from math import isfinite


def size(forecast: float) -> float:
    if not isfinite(forecast):
        raise ValueError("Expected a finite forecast")
    return min(0.5, max(-0.5, forecast / 0.002))


@dataclass
class PaperLedger:
    bps: float = 10
    marked: float = field(default=0.0, init=False)
    turnover: float = field(default=0.0, init=False)
    gross: float = field(default=0.0, init=False)

    def __post_init__(self):
        if not isfinite(self.bps) or self.bps < 0:
            raise ValueError("Invalid one-way cost")

    @property
    def cost(self):
        return self.turnover * self.bps / 10000

    @property
    def net(self):
        return self.gross - self.cost

    def mark(self, target: float, realized: float):
        """Rebalance at the opening mark, then hold the units over one period."""
        if not isfinite(target) or abs(target) > 0.5:
            raise ValueError("Target exceeds fixed risk budget")
        if not isfinite(realized) or realized <= -1:
            raise ValueError("Invalid spot return")
        self.turnover += abs(target - self.marked)
        self.gross += target * realized
        self.marked = target * (1 + realized)

    def close(self):
        self.turnover += abs(self.marked)
        self.marked = 0.0
