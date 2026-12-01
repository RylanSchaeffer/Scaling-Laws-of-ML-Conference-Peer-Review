"""Inflated papers: how much of each tier they take (docs/inflated_papers.md, Section 8 of the paper).

An inflated paper looks `inflation` points better than its true quality to every reviewer and chair of both
reviews (model.sample_inflation). One call simulates `reps` conferences of N submissions on a model `m` with
m.inflated > 0 and reports, per conference and averaged:

  share_{x}         the share of the first review's set x that is inflated: x is a cut of `cut_sizes`
                    (best, oral_or_better, spot_or_better, accept_or_better: the Best Papers and the "or Better"
                    sets) or a separate tier between two cuts (oral, spot, accept; tiers.bands)
  out_{cut}         the share of the first review's cut (best, oral_or_better, ...: K papers) that is outside the
                    true top K, i.e. does not belong there by true quality, inflated or not
  won_{cut}         places won by inflation: the share of the cut's places held by a paper that would not hold its
                    place without its inflation, with the same reviewers and chairs (the conference rescored from the
                    same random draws with every inflation removed); only inflated papers can win a place this way
  undeserved_won_{cut}  undeserved places won by inflation: places won by inflation whose paper is also outside the
                    true top K (the paper's headline measure)
  pi_hat            the share of all submissions that is inflated (equals m.inflated in expectation)
  pctl_best         the mean true percentile F(q) of the Best Papers

With `second`, a second review redraws every reviewer's noise, detection and chairs' call (the inflation is
part of the paper and stays). Pooled over all of the first review's Best Papers:

  again_{all,infl,honest}       the proportion that the second review makes Best Papers again
  accepted2_{all,infl,honest}   the proportion that the second review accepts (Accepted or Better)
  in2_{cut}_{infl,honest}       the proportion that the second review puts in each cut of `cut_sizes` (the Best
                                Papers and each "or Better" set); the separate tiers are their differences

With `payoff_edges` (bin edges in SD units of the true quality, z = (q - mu_true) / sigma_true), counts per bin of
all, Best Papers and Accepted or Better, for inflated and for honest papers: payoff_{infl,honest}_{n,best,acc}.
"""

from __future__ import annotations

import time

import numpy as np

from .model import ReviewModel, _noise, award_order, jitter, quality_cdf, sample_inflation, sample_quality, sample_scores, snap
from .simulate import _Acc, _thresholds
from .tiers import bands


def two_worlds(rng: np.random.Generator, q: np.ndarray, m: ReviewModel, delta: np.ndarray, flag: np.ndarray,
               n_accepted: int) -> tuple[np.ndarray, np.ndarray]:
    """One review of a conference twice from the same random draws: with the inflation (t_inf) and with every
    inflation removed (t_hon), returning both award orderings (model.award_order).

    It draws exactly the random numbers that award_order(rng, jitter(rng, sample_scores(rng, q, m, delta), m), m,
    n_accepted, delta) draws, in the same order, and t_inf equals that ordering bit for bit; t_hon equals the same
    calls with delta=None from the same state. Removing the inflation changes only the inflated papers' reviews.
    """
    if m.careless > 0:
        raise NotImplementedError("two_worlds does not model careless reviews")
    seen = q + delta
    if m.gaussian_shortcut:
        z = np.sqrt(m.sigma_u**2 + m.sigma_eps**2 / m.R) * rng.standard_normal(q.shape)
        s_inf, s_hon = seen + z, q + z
    else:
        u = m.sigma_u * rng.standard_normal(q.shape) if m.sigma_u > 0 else None
        base = seen if u is None else seen + u
        noise = _noise(rng, q.shape + (m.R,), m)
        reviews = base[..., None] + noise
        if m.detect > 0:
            caught = (rng.random(reviews.shape) < m.detect) & (delta > 0)[..., None]
            reviews = np.where(caught, reviews - delta[..., None] - m.detect_penalty, reviews)
        pts = m.points
        s_inf = (reviews if pts is None else snap(reviews, pts)).mean(axis=-1)
        s_hon = s_inf.copy()
        hb = (q if u is None else q + u)[flag][..., None] + noise[flag]  # the inflated papers' reviews without inflation
        s_hon[flag] = (hb if pts is None else snap(hb, pts)).mean(axis=-1)
    j = jitter(rng, np.zeros_like(s_inf), m)  # the same tie-breaking noise in both worlds
    s_inf, s_hon = s_inf + j, s_hon + j
    chairs_check = m.chair_detect > 0
    if m.sigma_award == 0 and not chairs_check:
        return s_inf, s_hon
    N, A = s_inf.shape[-1], int(n_accepted)
    thr_inf = np.partition(s_inf, N - A, axis=-1)[..., N - A][..., None]
    thr_hon = np.partition(s_hon, N - A, axis=-1)[..., N - A][..., None]
    eta = m.sigma_award * rng.standard_normal(s_inf.shape) if m.sigma_award > 0 else 0.0
    t_inf, t_hon = s_inf + eta, s_hon + eta
    if chairs_check:
        caught = (rng.random(s_inf.shape) < m.chair_detect) & (delta > 0)
        t_inf = t_inf - np.where(caught, delta + m.detect_penalty, 0.0)
    return np.where(s_inf >= thr_inf, t_inf, s_inf - 100.0), np.where(s_hon >= thr_hon, t_hon, s_hon - 100.0)


def simulate_inflated(
    m: ReviewModel,
    N: int,
    reps: int,
    cut_sizes: dict[str, int],
    seed: int,
    second: bool = False,
    payoff_edges: np.ndarray | None = None,
    n_best: int = 3,
    chunk_elems: float = 4e6,
) -> dict:
    if m.inflated <= 0:
        raise ValueError("simulate_inflated needs a model with inflated papers (m.inflated > 0)")
    A = int(cut_sizes["accept_or_better"])
    bd = {x: lu for x, lu in bands(cut_sizes, N).items() if x not in ("best", "reject") and lu[1] > lu[0]}
    rng = np.random.default_rng(seed)
    per_paper = m.R if not m.gaussian_shortcut else 1
    chunk = max(1, int(chunk_elems // (N * per_paper * (2 if second else 1))))
    acc = _Acc()
    pooled = {k: 0.0 for k in ("again_infl", "again_honest", "acc2_infl", "acc2_honest", "n_infl", "n_honest")}
    nb = 0 if payoff_edges is None else len(payoff_edges) + 1
    pay = {f"payoff_{g}_{k}": np.zeros(nb) for g in ("infl", "honest") for k in ("n", "best", "acc")}
    t0 = time.perf_counter()
    done = 0
    while done < reps:
        r = min(chunk, reps - done)
        rows = np.arange(r)[:, None]
        q = sample_quality(rng, (r, N), m)
        flag, delta = sample_inflation(rng, (r, N), m)
        t, t_hon = two_worlds(rng, q, m, delta, flag, A)  # t: this review; t_hon: the same review without inflation
        order = np.argsort(-t, axis=1)
        fo = flag[rows, order]
        Ks = [int(K) for K in cut_sizes.values()]
        thr = _thresholds(q, Ks)  # the K-th best true quality of each conference
        thr_hon = _thresholds(t_hon, Ks)  # the K-th place of the conference without inflation
        for name, K in cut_sizes.items():
            K = int(K)
            members = order[:, :K]
            acc.add(f"share_{name}", fo[:, :K].mean(1))
            outside = q[rows, members] < thr[K][:, None]  # not in the true top K: does not deserve its place in this cut
            acc.add(f"out_{name}", outside.mean(1))
            won = t_hon[rows, members] < thr_hon[K][:, None]  # would not hold this place without the inflation
            acc.add(f"won_{name}", won.mean(1))
            acc.add(f"undeserved_won_{name}", (won & outside).mean(1))
        for x, (lo, hi) in bd.items():
            acc.add(f"share_{x}", fo[:, lo:hi].mean(1))
        acc.add("pi_hat", flag.mean(1))
        W = order[:, :n_best]
        acc.add("pctl_best", quality_cdf(q[rows, W], m).mean(1))
        if second:
            t2 = award_order(rng, jitter(rng, sample_scores(rng, q, m, delta), m), m, A, delta)
            rank2 = (t2[:, :, None] > t2[rows, W][:, None, :]).sum(1)  # 0-based rank of each Best Paper by review 2
            fW = flag[rows, W]
            again, acc2 = rank2 < n_best, rank2 < A
            pooled["again_infl"] += (again & fW).sum()
            pooled["again_honest"] += (again & ~fW).sum()
            pooled["acc2_infl"] += (acc2 & fW).sum()
            pooled["acc2_honest"] += (acc2 & ~fW).sum()
            pooled["n_infl"] += fW.sum()
            pooled["n_honest"] += (~fW).sum()
            for name, K in cut_sizes.items():
                within = rank2 < int(K)
                pooled[f"in2_{name}_infl"] = pooled.get(f"in2_{name}_infl", 0.0) + (within & fW).sum()
                pooled[f"in2_{name}_honest"] = pooled.get(f"in2_{name}_honest", 0.0) + (within & ~fW).sum()
        if payoff_edges is not None:
            rank = np.empty_like(order)
            rank[rows, order] = np.arange(N)[None, :]
            b = np.digitize((q - m.mu_true) / m.sigma_true, payoff_edges)
            for g, mask in (("infl", flag), ("honest", ~flag)):
                bb = b[mask]
                pay[f"payoff_{g}_n"] += np.bincount(bb, minlength=nb)
                pay[f"payoff_{g}_best"] += np.bincount(bb[rank[mask] < n_best], minlength=nb)
                pay[f"payoff_{g}_acc"] += np.bincount(bb[rank[mask] < A], minlength=nb)
        done += r
    out = {**m.as_dict(), "N": N, "reps": reps, "seed": seed, "accepted": A}
    out.update({f"n_{k}": int(v) for k, v in cut_sizes.items()})
    out.update(acc.summary())
    if second:
        def prop(k, n):
            p = pooled[k] / pooled[n] if pooled[n] else np.nan
            return p, (np.sqrt(p * (1 - p) / pooled[n]) if pooled[n] else np.nan)
        n_all = pooled["n_infl"] + pooled["n_honest"]
        for kind, (ki, kh) in (("again", ("again_infl", "again_honest")), ("accepted2", ("acc2_infl", "acc2_honest"))):
            p_all = (pooled[ki] + pooled[kh]) / n_all
            out[f"{kind}_all"], out[f"{kind}_all_se"] = p_all, np.sqrt(p_all * (1 - p_all) / n_all)
            out[f"{kind}_infl"], out[f"{kind}_infl_se"] = prop(ki, "n_infl")
            out[f"{kind}_honest"], out[f"{kind}_honest_se"] = prop(kh, "n_honest")
        out["n_best_infl"], out["n_best_honest"] = int(pooled["n_infl"]), int(pooled["n_honest"])
        for name in cut_sizes:
            for g in ("infl", "honest"):
                out[f"in2_{name}_{g}"] = pooled[f"in2_{name}_{g}"] / pooled[f"n_{g}"] if pooled[f"n_{g}"] else np.nan
    if payoff_edges is not None:
        out["payoff"] = {k: v.tolist() for k, v in pay.items()}
    out["wall_s"] = time.perf_counter() - t0
    return out
