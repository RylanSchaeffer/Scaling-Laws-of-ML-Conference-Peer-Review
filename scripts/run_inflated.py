"""Inflated papers on the main model (Section 8 of the paper; docs/inflated_papers.md).

A share pi of submissions look delta points better than they are to every reviewer and chair of both reviews
(peerreview.model.sample_inflation). The observed mean and spread of quality are held at the main model's, so
the true quality narrows (inflation_hold = "observed"); cells where the inflation alone would exceed the observed
spread are skipped. Parts, each written to results/inflated_{part}.csv:

  calibration  two-review disagreement at the NeurIPS 2021 acceptance rate, with and without inflation, at the
               main model's reviewer noise (does inflation move the calibration?)
  sigma        the reviewer noise refitted for every (pi, delta) of the grid so that two reviews again disagree
               on 51% of accepted papers (results/inflated_sigma.csv), as every variant of the paper is refitted;
               the phase, scaling, line and detect parts use it, the robust part does not
  phase        the phase diagrams' pi x delta grid at NeurIPS 2026 (its submissions, acceptance rate, Oral and Spotlight
               counts), with a second review, and pi = 1% without inflation
  scaling      the growth relplot: the phase diagrams' pi at delta = 1, 2 and 3, at N = 1K, 3.2K, 10K, 32K and 100K with the fitted tier sizes
  line         pi = 1% at delta = 0, 2 and 3 at NeurIPS 2026 with many replays: the second review, split into inflated
               and honest Best Papers, and each author's chances by true quality (results/inflated_payoff.csv)
  detect       at the central scenario (pi = 1%, delta = 2) at NeurIPS 2026: reviewer detection d x reviews per
               paper, and chair detection at four reviews
  robust       the pessimistic and optimistic levels, continuous scores, half-normal inflation and the true
               spread held, at NeurIPS 2026 with pi = 1% and delta = 2 and 3

Usage: uv run python scripts/run_inflated.py [parts...] [--workers 8] [--quick]
"""
from __future__ import annotations

import argparse
import functools
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed

import numpy as np
import pandas as pd

from peerreview.calibrate import calibrate_sigma_eps
from peerreview.inflated import simulate_inflated
from peerreview.levels import CAL_ALPHA, LEVELS, ROOT, calibrated, main_model, target_dis
from peerreview.simulate import disagreement, stable_seed
from peerreview.tiers import cuts, fitted_count

RES = os.path.join(ROOT, "results")
PIS = [0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1]  # the phase diagrams' columns (fig:inflated): up to 1 submission in 10 inflated
DELTAS = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0]  # their rows: up to 3 points, a true 6 that reads as a 9
GROWTH_DELTAS = [1.0, 2.0, 3.0]  # the growth relplot's rows (fig:inflated_growth)
LINE_DELTAS = [0.0, 2.0, 3.0]  # the second review: no inflation, the quoted scenario, and 6 -> 9
SCALING_N = [1000, 3162, 10000, 31623, 100000]  # every other point of run_best_paper.N_GRID
CENTRAL = (0.01, 2.0)  # the scenario the text quotes
NEURIPS_2026 = dict(N=30709, alpha=0.257, n_oral_or_better=112, spotlights=292)  # data/venues.csv, data/spotlights.csv
PAYOFF_EDGES = np.round(np.arange(-1.0, 4.51, 0.25), 2)  # SD units of true quality


def feasible(pi: float, delta: float, dist: str = "const") -> bool:
    m2 = delta**2 if dist == "const" else delta**2 * np.pi / 2
    return pi * m2 - (pi * delta) ** 2 < 0.999 * 1.2**2


def neurips_cuts() -> tuple[int, dict]:
    v = NEURIPS_2026
    return v["N"], cuts(3, v["n_oral_or_better"], v["spotlights"], int(round(v["alpha"] * v["N"])))


def grid_cuts(N: int) -> dict:
    fits = pd.read_csv(os.path.join(RES, "tier_sizes.csv"))
    return cuts(3, fitted_count(fits, "oral_or_better", N), fitted_count(fits, "spot", N), int(round(0.25 * N)))


def base_model(level: str = "central", scale: str = "int10", R: int = 4):
    """The main model calibrated at four reviews; other R keep each reviewer's noise (more reviewers, same reviewers)."""
    return calibrated(main_model(scale=scale), level).replace(R=R)


SIGMA_CSV = os.path.join(RES, "inflated_sigma.csv")  # written by the sigma part


@functools.lru_cache(maxsize=1)
def refit_table() -> dict:
    d = pd.read_csv(SIGMA_CSV)
    return {(round(float(r.pi), 4), round(float(r.delta), 2)): float(r.sigma_eps) for r in d.itertuples()}


def job(spec: dict) -> dict:
    t0 = time.perf_counter()
    m = base_model(spec.get("level", "central"), spec.get("scale", "int10"), spec.get("R", 4)).replace(
        inflated=spec["pi"], inflation=spec["delta"], **spec.get("extra", {}))
    if spec.get("refit") and spec["delta"] > 0:
        m = m.replace(sigma_eps=refit_table()[(round(spec["pi"], 4), round(spec["delta"], 2))])
    if spec["part"] == "sigma":
        c = calibrate_sigma_eps(m, target_dis("central"), alpha=CAL_ALPHA, lo=1.5, hi=4.5)
        return {"pi": spec["pi"], "delta": spec["delta"], "sigma_eps_main": base_model().sigma_eps,
                **{k: c[k] for k in ("sigma_eps", "achieved", "achieved_se", "target", "converged", "N", "reps", "seed")}}
    if spec["part"] == "calibration":
        seed = 20261130
        out = {**spec, "dis": disagreement(m, 5000, CAL_ALPHA, spec["reps"], seed)["dis"],
               "dis_none": disagreement(m.replace(inflated=0.0), 5000, CAL_ALPHA, spec["reps"], seed)["dis"],
               "target": target_dis(spec.get("level", "central")), "sigma_eps": m.sigma_eps}
        out.pop("extra", None)
        return out
    N, cut_sizes = spec["N"], spec["cuts"]
    seed = stable_seed(m.as_dict(), N, spec["reps"], "inflated", spec["part"])
    r = simulate_inflated(m, N, spec["reps"], cut_sizes, seed, second=spec.get("second", False),
                          payoff_edges=PAYOFF_EDGES if spec.get("payoff") else None)
    out = {k: v for k, v in spec.items() if k not in ("cuts", "extra")}
    out.update({k: v for k, v in r.items() if k != "payoff"})
    out.update({"sigma_true": m.sigma_true, "mu_true": m.mu_true, "sigma_eps": m.sigma_eps, "level": spec.get("level", "central")})
    if "payoff" in r:
        out["payoff"] = r["payoff"]
    out["job_s"] = time.perf_counter() - t0
    return out


def reps_for(N: int, quick: bool) -> int:
    r = 10_000 if N <= 1000 else 5000 if N <= 3200 else 2000 if N <= 32_000 else 1000
    return max(50, r // 20) if quick else r


def specs(part: str, quick: bool) -> list[dict]:
    out = []
    N26, c26 = neurips_cuts()
    if part == "calibration":
        for pi, d in [(0.01, 1), (0.01, 2), (0.01, 3), (0.01, 4), (0.05, 1), (0.05, 2), (0.05, 3), (0.05, 4),
                      (0.1, 1), (0.1, 2), (0.1, 3), (0.2, 1), (0.2, 2), (0.2, 2.5)]:
            out.append(dict(part=part, pi=pi, delta=float(d), reps=200 if quick else 2000))
    elif part == "sigma":
        for pi in PIS:
            for d in DELTAS:
                if d > 0 and feasible(pi, d):
                    out.append(dict(part=part, pi=pi, delta=d, reps=2000))
    elif part == "phase":
        cells = [(pi, d) for pi in PIS for d in DELTAS] + [(CENTRAL[0], 0.0)]  # and the lottery without inflation
        for pi, d in cells:
            if feasible(pi, d):
                out.append(dict(part=part, pi=pi, delta=d, N=N26, cuts=c26, reps=reps_for(N26, quick), second=True, refit=not quick))
    elif part == "scaling":
        for N in SCALING_N:
            for pi in PIS:
                for d in GROWTH_DELTAS:
                    if feasible(pi, d):
                        out.append(dict(part=part, pi=pi, delta=d, N=N, cuts=grid_cuts(N), reps=reps_for(N, quick), refit=not quick))
    elif part == "line":
        for d in LINE_DELTAS:
            out.append(dict(part=part, pi=CENTRAL[0], delta=d, N=N26, cuts=c26, reps=500 if quick else 10_000,
                            second=True, payoff=True, refit=not quick))
    elif part == "detect":
        rc = reps_for(N26, quick) // 2
        for cd in (0.25, 0.5):
            out.append(dict(part=part, kind="chairs", pi=CENTRAL[0], delta=CENTRAL[1], N=N26, cuts=c26, reps=rc,
                            extra={"chair_detect": cd}, chair_detect=cd, R=4, refit=not quick))
        for det in (0.0, 0.1, 0.25, 0.5):
            for R in (2, 3, 4, 6, 8, 12, 16):
                out.append(dict(part=part, kind="reviews", pi=CENTRAL[0], delta=CENTRAL[1], N=N26, cuts=c26,
                                reps=reps_for(N26, quick), extra={"detect": det}, detect=det, R=R, refit=not quick))
    elif part == "robust":
        coarse = [(CENTRAL[0], CENTRAL[1]), (CENTRAL[0], 3.0)]  # the scenario the text quotes, and 6 -> 9
        rc = reps_for(N26, quick) // 2
        variants = [("pessimistic", {"level": "pessimistic"}, {}), ("optimistic", {"level": "optimistic"}, {}),
                    ("continuous", {"scale": "continuous"}, {}), ("halfnormal", {}, {"inflation_dist": "halfnormal"}),
                    ("true_spread", {}, {"inflation_hold": "true"})]
        for name, kw, extra in variants:
            for pi, d in coarse:
                if extra.get("inflation_hold") == "true" or feasible(pi, d, extra.get("inflation_dist", "const")):
                    out.append(dict(part=part, variant=name, pi=pi, delta=d, N=N26, cuts=c26, reps=rc, extra=extra, **kw))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("parts", nargs="*", default=["calibration", "sigma", "phase", "scaling", "line", "detect", "robust"])
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--quick", action="store_true", help="few replays, for a dry run")
    args = ap.parse_args()
    for part in args.parts:
        sp = specs(part, args.quick)
        sp.sort(key=lambda s: -s.get("N", 5000) * s["reps"] * s.get("R", 4))  # the longest jobs first
        t0, rows = time.perf_counter(), []
        with ProcessPoolExecutor(args.workers) as ex:
            futs = [ex.submit(job, s) for s in sp]
            for i, f in enumerate(as_completed(futs), 1):
                rows.append(f.result())
                if i % max(1, len(sp) // 10) == 0:
                    print(f"{part}: {i}/{len(sp)} in {time.perf_counter() - t0:.0f}s", flush=True)
        if part == "line":
            long = []
            for r in rows:
                p = r.pop("payoff")
                for g in ("infl", "honest"):
                    for b in range(len(PAYOFF_EDGES) + 1):
                        lo = -np.inf if b == 0 else PAYOFF_EDGES[b - 1]
                        hi = np.inf if b == len(PAYOFF_EDGES) else PAYOFF_EDGES[b]
                        long.append(dict(pi=r["pi"], delta=r["delta"], group=g, z_lo=lo, z_hi=hi,
                                         n=p[f"payoff_{g}_n"][b], best=p[f"payoff_{g}_best"][b], acc=p[f"payoff_{g}_acc"][b]))
            pd.DataFrame(long).to_csv(os.path.join(RES, "inflated_payoff.csv"), index=False)
        keys = [c for c in ("variant", "kind", "detect", "chair_detect", "R", "N", "pi", "delta") if any(c in r for r in rows)]
        df = pd.DataFrame(rows).sort_values(keys)
        df.to_csv(os.path.join(RES, f"inflated_{part}.csv"), index=False)
        print(f"wrote results/inflated_{part}.csv ({len(df)} rows) in {time.perf_counter() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
