
"""
RiderShield - Smoothed Visual Time-to-Collision (TTC).

Estimates optical TTC from tracked vehicle bounding-box expansion.

Uses a short history and linear regression to reduce noise.

This is an experimental optical TTC estimate, not a validated
collision prediction or certified safety system.
"""

import math
from collections import deque


class VisualTTC:
    def __init__(self, history_size=6, min_samples=4):
        self.previous = {}
        self.history_size = history_size
        self.min_samples = min_samples

    def reset_all(self):
        self.previous.clear()

    def reset_track(self, tid):
        self.previous.pop(tid, None)

    def update(self, tracked_objects, cap_ts):
        results = {}
        active = set()

        for obj in tracked_objects:
            tid = obj["id"]
            active.add(tid)

            x1, _, x2, _ = obj["bbox"]
            width = float(x2 - x1)

            result = {
                "ttc": None,
                "reliable": False,
                "approaching": None,
                "samples": 0,
            }

            if not math.isfinite(width) or width <= 0:
                results[tid] = result
                continue

            if not math.isfinite(cap_ts):
                results[tid] = result
                continue

            if tid not in self.previous:
                self.previous[tid] = deque(
                    maxlen=self.history_size
                )

            history = self.previous[tid]

            # Reset history after a large frame gap.
            if history:
                dt = cap_ts - history[-1][0]

                if dt <= 0 or dt > 1.0:
                    history.clear()

            history.append((cap_ts, width))
            result["samples"] = len(history)

            if len(history) < self.min_samples:
                results[tid] = result
                continue

            # Linear regression of bounding-box width over time.
            times = [
                t - history[0][0]
                for t, _ in history
            ]

            widths = [
                w for _, w in history
            ]

            n = len(history)
            mean_t = sum(times) / n
            mean_w = sum(widths) / n

            numerator = sum(
                (t - mean_t) * (w - mean_w)
                for t, w in zip(times, widths)
            )

            denominator = sum(
                (t - mean_t) ** 2
                for t in times
            )

            if denominator <= 1e-9:
                results[tid] = result
                continue

            growth_rate = numerator / denominator

            # Reject weak or negative expansion.
            if growth_rate <= 0:
                result["approaching"] = False
                results[tid] = result
                continue

            # Calculate goodness of fit.
            intercept = mean_w - growth_rate * mean_t

            predictions = [
                intercept + growth_rate * t
                for t in times
            ]

            ss_res = sum(
                (w - p) ** 2
                for w, p in zip(widths, predictions)
            )

            ss_tot = sum(
                (w - mean_w) ** 2
                for w in widths
            )

            if ss_tot <= 1e-9:
                results[tid] = result
                continue

            r_squared = 1.0 - (ss_res / ss_tot)

            # Require sufficiently consistent expansion.
            if r_squared < 0.65:
                results[tid] = result
                continue

            # Optical TTC approximation: width / width growth rate.
            ttc = widths[-1] / growth_rate

            if not math.isfinite(ttc) or ttc <= 0:
                results[tid] = result
                continue

            result.update({
                "ttc": ttc,
                "reliable": True,
                "approaching": True,
                "samples": n,
            })

            results[tid] = result

        # Remove tracks that disappeared.
        for tid in list(self.previous):
            if tid not in active:
                self.reset_track(tid)

        return results
