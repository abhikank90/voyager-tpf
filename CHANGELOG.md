# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.5.3] - Unreleased

Packaging release over v1.5.2. No agent behaviour, fixtures, results or
measured numbers changed.

### Changed

- Package code moved under `src/` (`src/agents`, `src/api`, `src/config`,
  `src/graph`, `src/langsmith_custom`, `src/metrics`). Import paths are
  unchanged once the package is installed. The `metrics/*.jsonl` captures stay
  where they were.
- `LICENSE` renamed to `LICENSE.txt`. The MIT license is now declared in the
  package metadata and shipped with the wheel (requires hatchling 1.27 or later).
- Scripts and tests add `src/` to their import path, so they run from a plain
  checkout as well as an installed environment.
- The API Docker image copies the full project before installing it.
- Documentation file references point at the new `src/` paths.

## [1.5.2] - 2026-12-02

Reporting release over v1.5.1. No session data, fixtures, agent code,
pre-registered test, pass flag or previously reported number changed.

### Added

- Fuller descriptive statistics and paper tables in `scripts/paper_numbers.py`
  (with new pure functions in `scripts/paper_stats.py`): per-arm descriptives,
  median/mean difference bootstrap CIs, extra Wilcoxon fields
  (`n_nonzero`, `p_method`, `zstatistic`), proportion `k`/`n`/Wilson CIs, a new
  `rows/descriptives` block, and the generated `results/v1.5/paper_tables.md` and
  `results/v1.5/figure_data/`. No confirmatory test, pass flag or previously
  reported number changed.
- The declared real-set sensitivity subsets (`rows/real_sensitivity`), the H1b
  restricted-to-<3-agent check (`rows/H1b/restricted_lt3`) and exact p-values in
  `paper_tables.md` (scientific notation below 0.001). The subsets are descriptive
  and pre-declared (protocol §13, f88b105); no confirmatory result changed.
- The two protocol §7 metrics not previously reported, in a new `rows/convergence`
  block: `resolution_rate_query` (per-session and per-query, Wilson CIs) and
  `rounds_to_converge` (R1/R2/R3/not converged), for synthetic, real and control ×
  every condition, plus `paper_tables.md` Table E. Descriptive only; no test, no pass
  flag and no previously reported number changed.
- The remaining protocol §12 (RQ4) reporting in `paper_numbers.py`: the shipped
  detector's rule-validation rejection rate (`rows/H4/llm/shipped_rule_validation`,
  overall and per type) and single-call precision (reported unavailable because the
  shipped report keeps only the union of the `llm_detector_repetitions` candidates),
  a `detector_cost_note` explaining why `rows/H4/detector_cost_usd` is `null`, and
  `paper_tables.md` Table F. Descriptive only; no confirmatory result changed. The
  §13 row also clarifies that `invocations` counts research-agent executions once per
  agent run (hub calls counted separately), which changes no reported number.

### Docs

- §13 rows for the four reporting additions above now carry their commit
  hashes (5a9a0fc, d63529e, 17c1838, a311f78).

## [1.5.1] - 2026-11-21

### Added

- The H1c cost half, reported descriptively in `paper_numbers`
  (`rows/H1/h1_c_cost`): one-sided paired bootstrap, synthetic −$0.0143/query
  (upper bound −$0.0105), real −$0.0205 (upper bound −$0.0144). Not in the Holm
  family and no pass flag; see §13.

### Fixed

- The `[1.5.0]` "Reported outcomes" line, which wrongly said H1/H4/H5 carry no
  pass flag. The corrected verdicts are in the 1.5.0 section.

### Docs

- §13 row for the H1c operationalisation gap (cost half reported descriptively).

## [1.5.0] - 2026-11-21

The v1.5 pre-registered evaluation. The full protocol is in
`docs/EVALUATION_PROTOCOL.md`; every number, with its inputs and method, is in
`results/v1.5/paper_numbers.{json,md}`.

### Added

- Refinement conditions `broadcast` (detected conflicts sent as a prose critique,
  interpreted by the flight and hotel agents) and `two_way` (re-runs exactly the
  agents it messages), alongside `baseline`, `targeted` and `full_rerun`.
- Trip-window rule `month-v1.5`: stay length is the trip window's nights for hotel
  pricing, experiences, option costs and itinerary dates.
- `control` inventory profile for mock mode (daytime flights, city-name hotels,
  within-budget prices).
- Failure handling (protocol §8): LLM and HTTP retries, a failure log
  (`results/v1.5/failures.csv`), rerun-once, and sharded runs
  (`scripts/run_shards.py`).
- Model manifest with canary prompts, snapshotted at the start and end of a run
  (`scripts/model_manifest.py`).
- Analysis and audit tooling: `scripts/paper_stats.py`, `scripts/paper_numbers.py`,
  `scripts/reconcile_billing.py` (two-file Console exports, filter by key ID),
  `scripts/build_h2c_packets.py`, `scripts/build_rater_kit.py`, and probe, variant,
  labeling-sheet and gold-merge options in `scripts/eval_hybrid_detection.py`.
- Per-component token and cost accounting, including the intent parser.

### Changed

- Option-generator `max_tokens` raised from 3000 to 8192. Template fallback
  itineraries are marked (`itinerary_fallback`) and logged per session.
- Agent errors now accumulate across graph nodes. In capture and replay, a session
  fails on any research-agent error, or on an option-generator error when flights
  and hotels are present. An empty-inventory result is recorded as a normal session.
- Integration tests run only when `VOYAGER_LIVE_TESTS=1` is set, so a full test run
  can no longer make billed API calls by accident.

### Fixed

- Capture mode stamps the trip-window anchor before any fixture is captured.
- Known city codes such as "NYC" resolve to an airport (JFK) before the 3-letter
  IATA passthrough.
- The RQ4 `shipped` variant drives the real client and refuses stub usage.
- `eval_hybrid_detection.py` loads `.env` before checking for the API key.
- `requirements-lock.txt` installs on Python 3.11 (Deprecated 1.3.1, numpy 2.4.6);
  the previous pins required Python 3.12.

### Evaluation

- Condition runs (`baseline`, `targeted`, `full_rerun`, `broadcast`, `two_way`)
  over 25 synthetic queries (mock inventory), 5 runs per condition: 625 sessions.
- Control profiles (10 control queries × 5 conditions × 3 runs): 150 sessions.
- Real-inventory lane: 1 capture (25 sessions, 10 recorded) plus 3 replays of the
  25 real queries × 5 conditions (375 sessions), replayed from the committed
  `fixtures/live_inventory_v1.5/` fixture set.
- H2c coherence audit: 30 plans sampled from resolved outcomes (seed 20261117),
  20 double-scored across two rounds.
- RQ4 hybrid-conflict-detector evaluation: 32 probes, deterministic rules vs
  LLM candidates (isolation and shipped variants), with a second labeler.
- Billing reconciliation against the Console exports
  (`results/v1.5/billing_reconciliation.*`).

### Reported outcomes

Against §9's criteria: H1a and H1c pass on synthetic (Holm p 1.79e-6 and 0.00029)
and are not significant on real (both 0.083); H1b passes all five terms; H1d fails
(cost CI [0.0101, 0.0218] lies above 0); H2a, H2b, H3a and H3b pass; H2c fails;
H4a fails (1 spurious conflict in 150 control sessions); the H4 LLM recall gain
(−0.368 isolation, 0.0 shipped) and false-positive re-run cost are reported, with
no pass criterion on recall gain; H5 is exploratory with no pass flag; billing
reconciliation fails (+1.18%). Corrected in 1.5.1; the original line wrongly said
H1/H4/H5 carry no pass flag.

### Deviations (logged in §13)

Aborted first window (key exposure); capture-lane defects and their fixes;
the narrowed capture guard; real-set provenance and sensitivity strata; the
RQ4 shipped stub-client re-run; the `paper_numbers` candidate-field fix; the
second labeler's self-check; the billing reconciliation fail (+1.18%) and its
itemization; H2c eligibility and mock-only sample; the H2c contingency round.

## [1.4.2] - 2026-11-16

### Fixed

- Trip options showed $0 for flights, hotels and experiences. The option
  generator read `price` and `price_per_night`, which no agent writes; it now
  reads `price_usd`, `total_usd`, `price_per_night_usd` and `cost_usd`.
- Trip options could use a different flight or hotel from the one the
  refinement rounds settled on, so a delivered option could still contain a
  conflict that the final audit reported as resolved. All three options are now
  built on the coordinated `selected_flight` and `selected_hotel`; the styles
  differ in experiences, food and extras.
- The itinerary prompt now includes the flight's arrival time, the hotel's area
  and the month's weather, and asks for Day 1 to start after arrival.

Conflict detection, routing and the `scripts/reproduce.sh` metrics are
unchanged: the option generator runs after the final audit.

## [1.4.1] - 2026-11-14

### Added

- JOSS paper (`paper/paper.md`) and draft-PDF workflow.

### Changed

- Project renamed from `voyager-travel-agent` to **Voyager-TPF** (repository
  `abhikank90/voyager-tpf`, package `voyager-tpf`) to distinguish it from other
  projects named Voyager. GitHub redirects the old repository URL.

## [1.4.0] - 2026-10-16

### Added

- Replay now records intent and experiences as fixtures, so LLM-generated
  research outputs are replayed instead of regenerated. Intent parser outputs recorded in
  `*_intent.json`, experience agent outputs in `*_experiences.json`.
  Consecutive replay runs produce identical Round-1 conflict types and
  final counts on all 24 query pairs.
- Timezone-independent replay anchor date (fixtures/live_inventory manifest)
  enables stable replay across timezones.
- Research-round exceptions are recorded in `state["errors"]` instead of
  being silently dropped.

### Changed

- `benchmarks/expected_replay.json` now holds the single reproducible v1.4
  result instead of midpoints across varying v1.3 runs. The v1.4 run matches
  v1.3 run 1 exactly; expected values move accordingly
  (unsatisfiable_constraint_rate_pct 64 → 67, baseline conflicts
  1.28 → 1.25, Round-1 location_mismatch 17 → 16).
- Per-query tolerance for q0 removed: its variance came from the experience
  list being regenerated on every replay run.

### Fixed

- Replay non-determinism from regenerating LLM outputs at temperature 0
  on each run. Reported by @KalyanMatta-SDE (#23).

## [1.3.0] - 2026-10-03

### Fixed

- Round 3 now re-runs only the designated resolver for each surviving
  conflict type, matching the documented one-direction rule; it previously
  re-ran all conflict participants (#11). Measured post-fix (three replay
  runs, results/v1.3/): post-refinement introductions 0.25–0.42 → 0.0/query,
  agent-call savings 36.9% → 45.2%, mean re-executed agents 3.46 → 2.42;
  resolution rate unchanged at 10%, reopened conflicts 0.

## [1.2.0] - 2026-10-02

### Added

- One-command benchmark reproduction: scripts/reproduce.sh with
  tolerance-aware expected-value checks (compare_results.py,
  benchmarks/expected_replay.json)
- DESIGN.md — design rationale, trade-offs, and rejected alternatives
- CONTRIBUTING.md, CHANGELOG.md, Support & Governance section, codemeta.json
- Replay verification artifacts (results/v1.2/)

### Changed

- Replay is date-stable: query dates anchor to the fixture manifest's
  capture date, so replay works on any day after capture
- Replay decoding pinned to temperature 0 via the central
  effective_temperature() resolver (override: VOYAGER_TEMPERATURE_OVERRIDE)
- README: research-testbed positioning, statement of need, reproduce docs
- Canonical Zenodo concept DOI across README and CITATION.cff

### Fixed

- Replay fixtures unfindable across calendar days (query dates were derived
  from the wall clock)
- Benchmark runner applies query offset before limit
- Ruff E501 regressions from the temperature-routing change

## [1.1.0] - 2026-09-05

Tag: `v1.1-infoq`. Live capture/replay benchmark work (real API inventory,
hash-verified fixtures, deterministic replay).

### Added

- v1.1 live inventory capture/replay: SerpApi + Nuitee + OpenWeather providers,
  hash-verified fixtures, and conflict lifecycle tracking
  ([e532da9](https://github.com/abhikank90/voyager-tpf/commit/e532da9))
- v1.1 benchmark artifacts: mock + capture + replay (11 queries)
  ([2f04296](https://github.com/abhikank90/voyager-tpf/commit/2f04296))

### Changed

- Gate geocoding to capture/replay modes; mock mode stays offline deterministic
  ([cde0608](https://github.com/abhikank90/voyager-tpf/commit/cde0608))
- Align eval model with benchmark model (claude-sonnet-4-6)
  ([c43d406](https://github.com/abhikank90/voyager-tpf/commit/c43d406))
- Update README, GETTING_STARTED, ARCHITECTURE, API_REQUIREMENTS, TESTING for v1.1
  ([2f11d11](https://github.com/abhikank90/voyager-tpf/commit/2f11d11),
  [bc14e92](https://github.com/abhikank90/voyager-tpf/commit/bc14e92))

## [1.0.0] - 2026-05-15

Initial public release. Tags: `v1.0`, `v1.0-infoq`. Covers work from the
initial commit (2026-05-15) through the Zenodo DOI registration (2026-07-08).

### Added

- Initial commit: Voyager Travel Agent v1
  ([7e3f414](https://github.com/abhikank90/voyager-tpf/commit/7e3f414))
- Metrics instrumentation for InfoQ article benchmarks
  ([9fff1ff](https://github.com/abhikank90/voyager-tpf/commit/9fff1ff))
- Close open-circuit feedback loop: research agents now read collaboration
  messages ([6c70c38](https://github.com/abhikank90/voyager-tpf/commit/6c70c38))
- MIT License ([34a6064](https://github.com/abhikank90/voyager-tpf/commit/34a6064))
- ARCHITECTURE.md and README feedback-loop details
  ([fc8b75a](https://github.com/abhikank90/voyager-tpf/commit/fc8b75a))
- Per-model pricing, complete token tracking, round 2/3 duration
  instrumentation, pinned per-agent models via config, conflict evidence in
  sessions, hybrid detection eval script
  ([d770645](https://github.com/abhikank90/voyager-tpf/commit/d770645))
- CITATION.cff and Zenodo DOI
  ([ce5553b](https://github.com/abhikank90/voyager-tpf/commit/ce5553b),
  [c56f593](https://github.com/abhikank90/voyager-tpf/commit/c56f593))

### Changed

- Update architecture diagram width to 100%
  ([bc0a339](https://github.com/abhikank90/voyager-tpf/commit/bc0a339))
- Update demo GIF to 3x speed (71.7s)
  ([6ce9903](https://github.com/abhikank90/voyager-tpf/commit/6ce9903))
- Update README with latest benchmark details
  ([5b703f2](https://github.com/abhikank90/voyager-tpf/commit/5b703f2))
- Update ARCHITECTURE.md to reflect latest changes
  ([d443e37](https://github.com/abhikank90/voyager-tpf/commit/d443e37))
- Add benchmark methodology disclosure, model ID comments, and docstring note
  ([58b4d74](https://github.com/abhikank90/voyager-tpf/commit/58b4d74))
- Remove iteration-leftover diagram and demo-gif scripts
  ([e8a643f](https://github.com/abhikank90/voyager-tpf/commit/e8a643f))

### Fixed

- Structural bugs in conflict detectors and metrics instrumentation
  ([01017ad](https://github.com/abhikank90/voyager-tpf/commit/01017ad))
- Hotel resolution window mismatch; selection is now constraint-aware
  ([895a952](https://github.com/abhikank90/voyager-tpf/commit/895a952))
- CI pipeline: feedback loop, lint, tests, coverage, and frontend build
  ([9327668](https://github.com/abhikank90/voyager-tpf/commit/9327668))
- Frontend build: remove unused imports flagged by tsc
  ([2d87f9e](https://github.com/abhikank90/voyager-tpf/commit/2d87f9e))
- Docker deploy job no longer blocks when AWS creds are absent
  ([d879335](https://github.com/abhikank90/voyager-tpf/commit/d879335))
- Per-model cost computation and conflict evidence payloads
  ([ffe46ed](https://github.com/abhikank90/voyager-tpf/commit/ffe46ed))
- Cost tracking gaps: model attribution, missing callbacks, leak-proof session
  cost, regression tests
  ([cb877f9](https://github.com/abhikank90/voyager-tpf/commit/cb877f9))