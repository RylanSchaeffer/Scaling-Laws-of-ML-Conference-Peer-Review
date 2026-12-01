"""Inflated papers (peerreview.inflated, Section 8 of the paper)."""

import numpy as np
import pytest

from peerreview import analytic as an
from peerreview.inflated import simulate_inflated
from peerreview.model import INFLATION_FIELDS, ReviewModel, sample_inflation, sample_quality, sample_scores

CUTS = {"best": 3, "oral_or_better": 20, "spot_or_better": 80, "accept_or_better": 500}


def test_no_inflation_changes_nothing():
    m = ReviewModel(R=4, scale="int10", sigma_eps=2.3, sigma_award=0.6)
    assert not set(INFLATION_FIELDS) & set(m.as_dict())  # the seeds and CSV rows of every earlier model stay
    assert sample_inflation(np.random.default_rng(0), (3, 5), m) is None
    assert m.mu_true == m.mu_q and m.sigma_true == m.sigma_q


@pytest.mark.parametrize("dist", ["const", "halfnormal"])
def test_observed_spread_is_held(dist):
    m = ReviewModel(inflated=0.05, inflation=2.0, inflation_dist=dist)
    rng = np.random.default_rng(1)
    q = sample_quality(rng, 400_000, m)
    flag, delta = sample_inflation(rng, 400_000, m)
    seen = q + delta
    assert abs(seen.mean() - 5.0) < 0.01 and abs(seen.std() - 1.2) < 0.01
    assert abs(flag.mean() - 0.05) < 0.002 and abs(delta[flag].mean() - 2.0) < 0.02
    assert m.sigma_true < 1.2
    with pytest.raises(ValueError):
        ReviewModel(inflated=0.2, inflation=4.0)  # inflation alone would exceed the observed spread


def test_zero_inflation_is_proportional():
    m = ReviewModel(R=4, scale="int10", sigma_eps=2.3, sigma_award=0.6, inflated=0.1, inflation=0.0)
    r = simulate_inflated(m, 2000, 400, CUTS, seed=3)
    for k in ("best", "oral_or_better", "spot", "accept_or_better"):
        assert abs(r[f"share_{k}"] - 0.1) < 4 * r[f"share_{k}_se"] + 0.005


def test_inflation_is_enriched_at_the_top():
    m = ReviewModel(R=4, scale="int10", sigma_eps=2.3, sigma_award=0.6, inflated=0.02, inflation=2.0)
    r = simulate_inflated(m, 2000, 400, CUTS, seed=4, second=True)
    assert r["share_best"] > r["share_oral_or_better"] > r["share_spot_or_better"] > r["share_accept_or_better"] > 0.02
    assert r["again_infl"] > r["again_honest"]  # both reviews see the inflation, so they agree on it


def test_detection_removes_the_inflation():
    base = dict(R=4, sigma_eps=2.3, inflated=0.05, inflation=3.0)
    caught = ReviewModel(**base, detect=1.0)  # every reviewer sees the true quality
    rng = np.random.default_rng(5)
    q = sample_quality(rng, (2, 50_000), caught)
    flag, delta = sample_inflation(rng, (2, 50_000), caught)
    s = sample_scores(rng, q, caught, delta)
    resid = s - q
    assert abs(resid[flag].mean()) < 0.03 and abs(resid[~flag].mean()) < 0.01
    chairs = ReviewModel(**base, sigma_award=0.6, chair_detect=1.0, detect_penalty=100.0)
    r = simulate_inflated(chairs, 2000, 200, CUTS, seed=6)
    assert r["share_best"] == 0.0 and r["share_oral_or_better"] == 0.0  # the chairs catch every one
    assert r["share_accept_or_better"] > 0.05  # acceptance is by the scores, which the chairs do not change


def test_analytic_share_matches_continuous_simulation():
    pi, delta, N = 0.03, 2.0, 3000
    m = ReviewModel(R=4, sigma_eps=2.4, inflated=pi, inflation=delta)
    sigma = np.sqrt(m.sigma_true**2 + m.sigma_eps**2 / m.R)
    cuts = {"best": 3, "oral_or_better": 30, "accept_or_better": 750}
    r = simulate_inflated(m, N, 4000, cuts, seed=7)
    for k, K in cuts.items():
        a = an.inflated_share_top(N, K, pi, delta, sigma)
        assert abs(r[f"share_{k}"] - a) < 4 * r[f"share_{k}_se"] + 0.003, (k, r[f"share_{k}"], a)
    # the inflated share of a constant number tends to 1; a fixed proportion does not move
    assert an.inflated_share_top(10**6, 3, pi, delta, sigma) > an.inflated_share_top(10**4, 3, pi, delta, sigma) > 0.5
    assert abs(an.inflated_share_top(10**5, 25_000, pi, delta, sigma) - an.inflated_share_top(10**3, 250, pi, delta, sigma)) < 0.003
    # at N_half the top K are about half inflated
    Nh = an.inflated_half_N(3, pi, delta, sigma)
    assert 0.3 < an.inflated_share_top(Nh, 3, pi, delta, sigma) < 0.7


def test_out_of_class():
    m = ReviewModel(R=4, scale="int10", sigma_eps=2.3, sigma_award=0.6, inflated=0.05, inflation=0.0)
    r = simulate_inflated(m, 2000, 300, CUTS, seed=8)
    assert r["out_best"] > r["out_oral_or_better"] > r["out_accept_or_better"] > 0.2  # the lottery: most award places are out of class
    r2 = simulate_inflated(m.replace(inflation=3.0), 2000, 300, CUTS, seed=9)
    for k in CUTS:  # an undeserved place is out of class, and only inflated papers win places by inflation
        assert r2[f"undeserved_won_{k}"] <= min(r2[f"out_{k}"], r2[f"share_{k}"]) + 1e-12
    assert r2["undeserved_won_best"] > r2["undeserved_won_accept_or_better"] + 0.2  # inflation takes the awards


@pytest.mark.parametrize("kw", [dict(scale="int10", sigma_award=0.6), dict(scale="continuous", sigma_award=0.6),
                                dict(scale="int10", sigma_award=0.6, detect=0.3, chair_detect=0.4, detect_penalty=1.0),
                                dict(scale="int10", sigma_award=0.0, sigma_u=0.5)])
def test_two_worlds_match_the_simulator(kw):
    from peerreview.inflated import two_worlds
    from peerreview.model import award_order, jitter
    m = ReviewModel(R=4, sigma_eps=2.3, inflated=0.05, inflation=2.0, **kw)
    rng = np.random.default_rng(11)
    q = sample_quality(rng, (3, 1000), m)
    flag, delta = sample_inflation(rng, (3, 1000), m)
    state = rng.bit_generator.state
    t_inf, t_hon = two_worlds(rng, q, m, delta, flag, 250)
    after = rng.bit_generator.state
    r1 = np.random.default_rng(); r1.bit_generator.state = state
    ref = award_order(r1, jitter(r1, sample_scores(r1, q, m, delta), m), m, 250, delta)
    assert np.array_equal(t_inf, ref) and r1.bit_generator.state == after  # the same numbers and the same draws
    r2 = np.random.default_rng(); r2.bit_generator.state = state
    if m.detect == 0 and m.chair_detect == 0:
        ref_hon = award_order(r2, jitter(r2, sample_scores(r2, q, m, None), m), m, 250, None)
        assert np.array_equal(t_hon, ref_hon)  # without inflation: the same calls with no inflation


def test_places_won_by_inflation():
    m = ReviewModel(R=4, scale="int10", sigma_eps=2.3, sigma_award=0.6, inflated=0.02, inflation=0.0)
    r = simulate_inflated(m, 2000, 200, CUTS, seed=12)
    for k in CUTS:  # no inflation wins no place
        assert r[f"won_{k}"] == 0.0 and r[f"undeserved_won_{k}"] == 0.0
    r2 = simulate_inflated(m.replace(inflation=2.0), 2000, 300, CUTS, seed=13)
    for k in CUTS:
        assert r2[f"undeserved_won_{k}"] <= r2[f"won_{k}"] <= r2[f"share_{k}"] + 1e-12  # only inflated papers win places
    assert r2["won_best"] > r2["won_accept_or_better"]
