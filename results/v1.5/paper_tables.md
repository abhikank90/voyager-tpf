# Paper tables (v1.5)

Generated from `paper_numbers.json` only; no verdict or previously reported number is changed. p to three decimals at or above 0.001, otherwise scientific notation to two significant figures; costs in USD to four decimals; counts as median [Q1, Q3] (mean (SD)); proportions as % (Wilson 95% CI).

## Table A — confirmatory and exploratory tests

| Hypothesis | Set | Comparison | n (non-zero) | Test | Statistic | p | Holm p | Effect size [95% CI] | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| H1a | synthetic | targeted vs baseline (final_conflicts) | 25 (25) | Wilcoxon signed-rank (Pratt), one-sided less | 0 | 4.5 × 10⁻⁷ | 1.8 × 10⁻⁶ | median -2 [-2, -2]; rank-biserial -1 | pass (Holm p < 0.05) |
| H1a | real | targeted vs baseline (final_conflicts) | 25 (3) | Wilcoxon signed-rank (Pratt), one-sided less | 0 | 0.042 | 0.083 | median 0 [0, 0]; rank-biserial -1 | not significant |
| H1c | synthetic | targeted vs broadcast (final_conflicts) | 25 (14) | Wilcoxon signed-rank (Pratt), one-sided less | 0 | 9.8 × 10⁻⁵ | 2.9 × 10⁻⁴ | median -2 [-2, 0]; rank-biserial -1 | pass (Holm p < 0.05) |
| H1c | real | targeted vs broadcast (final_conflicts) | 25 (2) | Wilcoxon signed-rank (Pratt), one-sided less | 0 | 0.079 | 0.083 | median 0 [0, 0]; rank-biserial -1 | not significant |
| H1b | synthetic | targeted vs full_rerun (final_conflicts) | 25 | Paired bootstrap, one-sided upper (margin 0.1) | -0.36 | — | — | mean -0.36 [-0.68, -0.08] | pass |
| H1b | synthetic | targeted vs full_rerun (introductions) | 25 | Paired bootstrap, one-sided upper (margin 0) | -0.32 | — | — | mean -0.32 [-0.60, -0.08] | pass |
| H1b | synthetic | targeted vs full_rerun (reopened) | 25 | Paired bootstrap, one-sided upper (margin 0) | -0.20 | — | — | mean -0.20 [-0.36, -0.04] | pass |
| H1b | synthetic | targeted vs full_rerun (invocations) | 25 | Paired bootstrap, one-sided upper (margin 0) | -3.96 | — | — | mean -3.96 [-4.76, -3.20] | pass |
| H1b | synthetic | targeted vs full_rerun (cost_usd) | 25 | Paired bootstrap, one-sided upper (margin 0) | -0.0153 | — | — | mean -0.0153 [-0.0193, -0.0112] | pass |
| H1d | synthetic | targeted vs baseline (cost_usd) | 25 | Paired bootstrap, two-sided | 0.0158 | — | — | mean 0.0158 [0.0101, 0.0218] | fail (95% CI above 0) |
| H2a | synthetic | resolution_rate_conflict | 250 | Wilson 95% CI | 245/250 | — | — | 98.0% [95.4, 99.1] | pass |
| H2b | real | unresolved_reason classifiable | 107 | Wilson 95% CI / classifiable fraction | 107/107 | — | — | 100.0% | pass |
| H2c | synthetic (mock inventory) | fully coherent (assessable plans) | 30 | Proportion (Wilson 95% CI) | 6/30 | — | — | 20.0% [9.5, 37.3] | fail |
| H3a | real | replay determinism | 125 | Exact match across replays | 125/125 | — | — | 100.0% [97.0, 100.0] | pass |
| H3b | real | variance from non-conflict components | — | Per-component CV | 1 | — | — | 100.0% | pass |
| H4a | control | rules spurious on controls | 150 | Spurious sessions (Wilson 95% CI) | 1/150 | — | — | 0.7% [0.1, 3.7] | fail |
| H4b | probes | LLM detector recall gain | 32 | Recall gain (isolation / shipped) | -0.368 / 0 | — | — | fp re-run cost $0.0124 | not supported (no §9 pass criterion) |
| H5 | synthetic | two_way vs targeted (reopened) | 25 (4) | Wilcoxon signed-rank (Pratt), one-sided greater | 94 | 0.023 | — | median 0 [0, 0]; rank-biserial 1 | exploratory |
| H5 | synthetic | two_way vs targeted (r3_used) | 25 (13) | Wilcoxon signed-rank (Pratt), one-sided greater | 247 | 1.6 × 10⁻⁴ | — | median 1 [0, 1]; rank-biserial 1 | exploratory |
| Billing | window | cost reconciliation | — | Billing reconciliation | +1.18% | — | — | +1.18% | fail |

## Table B — per-condition descriptives, synthetic

| Condition | n queries | n sessions | final_conflicts | introductions | reopened | invocations | hub_calls | cost_usd | wall_s | R3 used |
|---|---|---|---|---|---|---|---|---|---|---|
| baseline | 25 | 125 | 2 [2, 2] (2 (0)) | 0 [0, 0] (0 (0)) | 0 [0, 0] (0 (0)) | 5 [5, 5] (5 (0)) | 1 [1, 1] (1 (0)) | 0.2543 [0.2063, 0.2874] (0.2454 (0.0479)) | 150.54 [128.66, 162.93] (144.29 (23.32)) | 0.0% |
| targeted | 25 | 125 | 0 [0, 0] (0.04 (0.20)) | 0 [0, 0] (0 (0)) | 0 [0, 0] (0 (0)) | 7 [7, 7] (7.04 (0.20)) | 2 [2, 2] (2 (0)) | 0.2794 [0.2327, 0.2949] (0.2612 (0.0481)) | 158.10 [146.53, 171.58] (153.23 (23.13)) | 4.0% |
| full_rerun | 25 | 125 | 0 [0, 0] (0.40 (0.82)) | 0 [0, 0] (0.32 (0.69)) | 0 [0, 0] (0.20 (0.41)) | 10 [10, 10] (11 (2.04)) | 2 [2, 2] (2 (0)) | 0.2889 [0.2514, 0.3081] (0.2765 (0.0468)) | 170.79 [160.86, 183.90] (167.42 (24.22)) | 25.6% |
| broadcast | 25 | 125 | 2 [0, 2] (1.12 (1.01)) | 1 [0, 2] (0.92 (0.91)) | 1 [0, 1] (0.60 (0.58)) | 15 [10, 15] (12.80 (2.53)) | 2 [2, 2] (2 (0)) | 0.2848 [0.2422, 0.3189] (0.2755 (0.0504)) | 173.04 [160.22, 188.96] (170 (24.42)) | 48.8% |
| two_way | 25 | 125 | 1 [0, 1] (0.56 (0.51)) | 1 [0, 2] (0.96 (0.93)) | 0 [0, 0] (0.16 (0.37)) | 10 [8, 10] (9.12 (1.01)) | 2 [2, 2] (2 (0)) | 0.2711 [0.2333, 0.3058] (0.2673 (0.0453)) | 168.53 [157.37, 185.48] (166.45 (22.15)) | 56.0% |

## Table C — per-condition descriptives, live flights with sandbox hotel inventory

| Condition | n queries | n sessions | final_conflicts | introductions | reopened | invocations | hub_calls | cost_usd | wall_s | R3 used |
|---|---|---|---|---|---|---|---|---|---|---|
| baseline | 25 | 25 | 1 [1, 2] (1.12 (0.73)) | 0 [0, 0] (0 (0)) | 0 [0, 0] (0 (0)) | 5 [5, 5] (5 (0)) | 1 [1, 1] (1 (0)) | 0.0290 [0.0252, 0.1887] (0.1042 (0.1035)) | 41.81 [38.18, 116.53] (75.86 (49.59)) | 0.0% |
| targeted | 25 | 25 | 1 [1, 1] (1 (0.71)) | 0 [0, 0] (0.16 (0.47)) | 0 [0, 0] (0 (0)) | 7 [7, 9] (7.16 (1.43)) | 2 [2, 2] (1.80 (0.41)) | 0.0268 [0.0233, 0.1963] (0.1081 (0.1091)) | 41.15 [36.18, 130.87] (81.07 (57.87)) | 76.0% |
| full_rerun | 25 | 25 | 1 [1, 2] (1.12 (0.73)) | 0 [0, 2] (0.72 (0.89)) | 0 [0, 0] (0.08 (0.40)) | 15 [15, 15] (13 (4.08)) | 2 [2, 2] (1.80 (0.41)) | 0.0587 [0.0531, 0.2232] (0.1307 (0.1112)) | 69.81 [62.55, 150.51] (101.53 (57.49)) | 80.0% |
| broadcast | 25 | 25 | 1 [1, 2] (1.08 (0.76)) | 0 [0, 2] (0.80 (0.91)) | 0 [0, 0] (0.08 (0.40)) | 15 [15, 15] (12.80 (4.10)) | 2 [2, 2] (1.80 (0.41)) | 0.0595 [0.0454, 0.2328] (0.1286 (0.1099)) | 74.58 [58.31, 162.75] (101.18 (57.35)) | 76.0% |
| two_way | 25 | 25 | 1 [1, 2] (1.08 (0.76)) | 2 [0, 2] (1.04 (1.02)) | 0 [0, 0] (0 (0)) | 9 [7, 9] (8 (2.12)) | 2 [2, 2] (1.80 (0.41)) | 0.0491 [0.0257, 0.2164] (0.1189 (0.1162)) | 65.43 [38.11, 157.84] (93.69 (64.70)) | 76.0% |

## Table D — Real-set sensitivity subsets

| Subset | n | H1a/H1c statistic | n non-zero | p | median diff [95% CI] | H3a | unresolved count |
|---|---|---|---|---|---|---|---|
| S_serpapi_flight | 14 | 0 / 0 | 3 / 2 | 0.042 / 0.079 | 0 [0, 0] / 0 [0, 0] | 70/70 | 43 |
| S_full_real | 5 | 0 / 0 | 1 / 1 | 0.500 / 0.500 | 0 [-1, 0] / 0 [-1, 0] | 25/25 | 27 |
| S_full_real_geo | 2 | descriptives only (n < 3) | descriptives only (n < 3) | descriptives only (n < 3) | descriptives only (n < 3) | — | — |

Subsets are descriptive and pre-declared (protocol §13, f88b105; `results/v1.5/real_set_strata.md`), defined before replay 1; no hypothesis is re-decided on them. S_full_real_geo (n = 2) reports descriptives only. Cells show H1a / H1c where tests apply.

## Table E — Resolution per query and rounds to converge

| Set | Condition | Conflicted queries n | Resolved k/n | Resolved % [Wilson CI] | R1 conflicts cleared by R1 | by R2 | by R3 | R1 conflicts not cleared | Sessions with introductions |
|---|---|---|---|---|---|---|---|---|---|
| synthetic | baseline | 25 | 0/25 | 0.0% [0.0, 13.3] | 0 | 0 | 0 | 125 | 0 |
| synthetic | targeted | 25 | 24/25 | 96.0% [80.5, 99.3] | 0 | 120 | 0 | 5 | 0 |
| synthetic | full_rerun | 25 | 20/25 | 80.0% [60.9, 91.1] | 0 | 121 | 0 | 4 | 31 |
| synthetic | broadcast | 25 | 11/25 | 44.0% [26.7, 62.9] | 0 | 125 | 0 | 0 | 61 |
| synthetic | two_way | 25 | 11/25 | 44.0% [26.7, 62.9] | 0 | 125 | 0 | 0 | 70 |
| real | baseline | 20 | 0/20 | 0.0% [0.0, 16.1] | 5 | 0 | 0 | 20 | 0 |
| real | targeted | 20 | 1/20 | 5.0% [0.9, 23.6] | 5 | 2 | 1 | 17 | 3 |
| real | full_rerun | 20 | 0/20 | 0.0% [0.0, 16.1] | 5 | 5 | 0 | 15 | 11 |
| real | broadcast | 20 | 1/20 | 5.0% [0.9, 23.6] | 5 | 7 | 0 | 13 | 12 |
| real | two_way | 20 | 1/20 | 5.0% [0.9, 23.6] | 5 | 6 | 0 | 14 | 13 |
| control | baseline | 0 | 0/0 | — | 30 | 0 | 0 | 0 | 0 |
| control | targeted | 0 | 0/0 | — | 30 | 0 | 0 | 0 | 0 |
| control | full_rerun | 0 | 0/0 | — | 29 | 1 | 0 | 0 | 1 |
| control | broadcast | 0 | 0/0 | — | 30 | 0 | 0 | 0 | 0 |
| control | two_way | 0 | 0/0 | — | 30 | 0 | 0 | 0 | 0 |

Descriptive only (protocol §7); no test and no pass flag. Resolution is the per-query version (conflicted query = per-query median R1 conflicts ≥ 1, resolved = per-query final_conflicts 0; median across runs, real = run_index 1); because it uses final_conflicts, it does count conflicts introduced after Round 1. The round counts are sessions by `convergence_summary.converged_round`, defined by `agents/conflicts.py` as "the earliest round after which no Round-1 conflict remains" — conflicts introduced after Round 1 are **not** counted there, so the `Sessions with introductions` column (≥ 1 post-Round-1 introduction) is reported alongside. The per-session resolution rates are in `paper_numbers.json`.

## Table F — RQ4 detector results

Precision and recall are micro-averaged over the seven probe types (`_precision_recall` tp/fp/fn summed), Wilson 95% CI; rules on synthetic use the manifest gold and controls have gold `none`.

| Detector | Configuration | n | Precision [95% CI] | Recall [95% CI] | Notes |
|---|---|---|---|---|---|
| Rules | synthetic | 25 queries | 100.0% [92.9, 100.0] | 100.0% [92.9, 100.0] | majority vote of R1 rule types across conditions and runs |
| Rules | controls | 150 sessions | — | — | spurious 1/150 sessions 0.7% [0.1, 3.7]; 1/10 queries |
| Rules | probes | 32 probes | 66.7% [39.1, 86.2] | 42.1% [23.1, 63.7] | deterministic detectors (identical under isolation and shipped) |
| LLM (isolation) | probes | 32 probes | 100.0% [20.7, 100.0] | 5.3% [0.9, 24.6] | standalone detector, temperature 0, run 1 |
| LLM (shipped, union) | probes | 32 probes | 60.0% [23.1, 88.2] | 15.8% [5.5, 37.6] | in-hub detector, union of 3 repetitions |
| LLM (shipped, single call) | probes | — | unavailable | unavailable | The shipped report (results/v1.5/rq4/shipped.json) stores only the union of the llm_detector_repetitions candidates per probe (the `candidates` field = the hub's llm_candidate_conflicts); per-repetition candidate lists are not retained, so single-call precision cannot be computed without approximating. |

Per-type precision and recall (Wilson 95% CI; — where the denominator is 0).

| Type | Rules P | Rules R | LLM isolation P | LLM isolation R | LLM shipped P | LLM shipped R |
|---|---|---|---|---|---|---|
| location_mismatch | 33.3% [6.1, 79.2] | 100.0% [20.7, 100.0] | — | 0.0% [0.0, 79.3] | 100.0% [20.7, 100.0] | 100.0% [20.7, 100.0] |
| timing_inefficiency | 100.0% [56.6, 100.0] | 83.3% [43.6, 97.0] | — | 0.0% [0.0, 39.0] | — | 0.0% [0.0, 39.0] |
| weather_activity_mismatch | 50.0% [15.0, 85.0] | 66.7% [20.8, 93.9] | 100.0% [20.7, 100.0] | 33.3% [6.1, 79.2] | 50.0% [15.0, 85.0] | 66.7% [20.8, 93.9] |
| checkin_impossible | — | 0.0% [0.0, 56.1] | — | 0.0% [0.0, 56.1] | — | 0.0% [0.0, 56.1] |
| budget_violation | — | 0.0% [0.0, 65.8] | — | 0.0% [0.0, 65.8] | — | 0.0% [0.0, 65.8] |
| visa_timing | — | 0.0% [0.0, 65.8] | — | 0.0% [0.0, 65.8] | — | 0.0% [0.0, 65.8] |
| preference_mismatch | — | 0.0% [0.0, 65.8] | — | 0.0% [0.0, 65.8] | — | 0.0% [0.0, 65.8] |

Aggregate detector metrics.

| Metric | Value | [95% CI] | Notes |
|---|---|---|---|
| Self-consistency (isolation, temperature 0) | 21/32 | 65.6% [48.3, 79.6] | same candidate type set across two calls |
| Rule-validation rejection rate (shipped) | 286/289 | 99.0% [97.0, 99.6] | rejected = the shipped report's `unverified` candidates |
| Recall gain (isolation) | -0.368 | — | recall(LLM run 1) − recall(rules) |
| Recall gain (shipped) | 0 | — | recall(rules ∪ validated) − recall(rules) |
| False-positive re-run cost (shipped) | $0.0124 | — | no-resolver candidates: 0 |
| Detector cost | — | — | No detector cost is available: the in-hub LLM candidate detector is off by default (VOYAGER_ENABLE_LLM_CONFLICT_CANDIDATES=0) and was not enabled for the benchmark runs, so no session logs the `collaboration_hub_llm_detector` component in `per_component_usage`. The only detector usage recorded is the standalone RQ4 evaluation (results/v1.5/rq4/shipped.json), which is not a per-session benchmark cost. |

Rules on probes are identical under the isolation and shipped variants (deterministic detectors). Single-call precision is unavailable because the shipped report keeps only the union of the `llm_detector_repetitions` candidates; rejected by rule validation = the shipped report's `unverified` candidates, n = its `candidates`.

