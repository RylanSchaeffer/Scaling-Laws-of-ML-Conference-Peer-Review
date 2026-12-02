# Inflated papers (Section 8 of the paper)

Done 2026-11-30. A share $\pi$ of submissions look $\delta$ points better than they are, through errors such as a
mistuned or missing baseline, test-set leakage or an exaggerated result, to every reviewer and chair of both
reviews. The model and its closed forms are in `docs/derivations.md` §15; the terms in `docs/terminology.md`; the
measures in `docs/metrics.md`.

## Where everything lives

| What | Where |
|---|---|
| Model fields (`inflated`, `inflation`, `inflation_dist`, `inflation_hold`, `detect`, `detect_penalty`, `chair_detect`) | `src/peerreview/model.py` |
| Simulation, and the same conference rescored without inflation (`two_worlds`) | `src/peerreview/inflated.py` |
| Closed forms for continuous scores | `src/peerreview/analytic.py` (`inflated_share_top`, `inflated_half_value`, `inflated_half_N`) |
| Grids: calibration, sigma, phase, scaling, line (and payoff), detect, robust | `scripts/run_inflated.py` → `results/inflated_*.csv` |
| Section 8's figure, the growth relplot (`fig:inflated_growth`); Appendix E's exact values at NeurIPS 2026, four π–δ panels (`fig:inflated`), and levers: second review, reviewers, catching, variants (`fig:inflated_levers`) | `scripts/make_figures.py` → `figures/fig9_inflated_growth`, `fig8_inflated`, `fig10_inflated_levers` |
| Every number Section 8 and Appendix E quote | `scripts/paper_numbers.py` (`inflated_numbers`) |
| Tests | `tests/test_inflated.py` |

Seeds are hashed from each cell's parameters, so adding or removing cells of a grid leaves every other cell's
numbers unchanged.

## Decisions

Rylan, 2026-11-30:

- **Name:** "inflated papers". It names the mechanism, looking better than they are, without implying intent;
  never "fraudulent", "dishonest" or "cheating".
- **Place:** a main-text section, Section 8, just before Opinionated Recommendations. Rylan handles the page
  count.
- **One quoted scenario:** 1% of papers inflated by 2 points, at NeurIPS 2026.
- **Measure: undeserved places won by inflation.** The share of a group's places held by a paper that would not
  hold its place without its inflation (same reviewers and chairs) and is not among the group's K best by true
  quality. Rejected: the inflated share (a truly top paper that is also inflated deserves its place) and
  "inflated and out of class" (it counts inflated papers that would have won their place anyway).
- **Section 8's figure is the growth relplot; the phase diagrams are Appendix E's exact values** (Rylan,
  2026-11-30). The phase diagrams are nearly the relplot's NeurIPS 2026 slice; they add printed values, inflations
  of 0.5, 1.5 and 2.5 points, and NeurIPS 2026's own tier sizes.
- **Examples of inflation:** "a mistuned baseline or an exaggerated result" in the abstract and introduction.
- **Phase diagrams:** four π–δ panels at NeurIPS 2026 (Best Papers, Oral or Better, Spotlight or Better, Accepted
  or Better). Each cell is shaded, with its value printed, on one shared colour bar at the right. Axis lines
  separate the tick labels from the cells, and there are no scenario boxes. π runs from 0.1% to 10% and δ from
  0.5 to 3 points; 20% and 4 points were judged unrealistic.
- **Growth relplot:** a seaborn relplot (kind line). x is submissions, y is the measure, both on log
  scales (Rylan, 2026-12-01: y from 0.05% to 100%), columns are the groups, rows are δ = 1, 2, 3, and hue is π on a
  log scale.
- **Related work:** Latona et al. (2024), "The AI Review Lottery", is cited, with its finding framed as alleged
  because it rests on language-model detectors.

Claude, 2026-11-30:

- Calibration holds the observed spread of quality at 1.2, so true quality narrows. The reviewer noise is
  refitted in every cell to NeurIPS 2021's 51% disagreement.
- The figures use the main model with its 1-to-10 ceiling. Continuous scores are a variant.

## Findings that are easy to miss

- The 1-to-10 ceiling roughly halves inflation's capture of the Best Papers: 46% against 77% with continuous
  scores at π = 1% and δ = 3. Inflated papers' reviews tie at 10 with the best honest papers, and the chairs'
  call decides among them.
- Inflation mostly takes places that other undeserving papers would have held: 98% of the Best Papers are out
  of class with or without it.
- More reviewers per paper let inflation win more, at every catch rate tested (0, 1 in 10, 1 in 4 and 1 in 2).
- A second review agrees more often as inflation grows, so agreement cannot detect it.

## Reproduce

```bash
uv run python scripts/run_inflated.py calibration sigma phase scaling line detect robust --workers 8
```

```bash
uv run python scripts/make_figures.py inflated inflated_growth inflated_levers && uv run python scripts/sync_paper_figures.py
```
