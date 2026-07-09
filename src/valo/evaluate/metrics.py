"""Scoring rules for probability forecasts."""
from __future__ import annotations

import math


def log_loss(probs: list[float], outcomes: list[int]) -> float:
    eps = 1e-9
    return sum(-math.log(min(max(p, eps), 1 - eps) if y else min(max(1 - p, eps), 1 - eps))
               for p, y in zip(probs, outcomes)) / max(len(probs), 1)


def brier(probs: list[float], outcomes: list[int]) -> float:
    return sum((p - y) ** 2 for p, y in zip(probs, outcomes)) / max(len(probs), 1)


def accuracy(probs: list[float], outcomes: list[int]) -> float:
    return sum((p >= 0.5) == bool(y) for p, y in zip(probs, outcomes)) / max(len(probs), 1)


def calibration(probs: list[float], outcomes: list[int], bins: int = 10) -> list[dict]:
    """Bucket forecasts by predicted probability: mean forecast vs observed rate per bucket."""
    buckets: list[list[tuple[float, int]]] = [[] for _ in range(bins)]
    for p, y in zip(probs, outcomes):
        buckets[min(int(p * bins), bins - 1)].append((p, y))
    out = []
    for i, b in enumerate(buckets):
        if b:
            out.append({"lo": i / bins, "hi": (i + 1) / bins, "n": len(b),
                        "mean_pred": sum(p for p, _ in b) / len(b),
                        "observed": sum(y for _, y in b) / len(b)})
    return out


def ece(probs: list[float], outcomes: list[int], bins: int = 10) -> float:
    """Expected calibration error: average |forecast - observed|, weighted by bucket size."""
    n = max(len(probs), 1)
    return sum(b["n"] / n * abs(b["mean_pred"] - b["observed"]) for b in calibration(probs, outcomes, bins))


def summarise(probs: list[float], outcomes: list[int]) -> dict:
    return {"n": len(probs), "log_loss": log_loss(probs, outcomes), "brier": brier(probs, outcomes),
            "accuracy": accuracy(probs, outcomes), "ece": ece(probs, outcomes)}
