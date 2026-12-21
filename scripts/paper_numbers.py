"""Regenerate every v1.5 paper number from ``results/v1.5/`` (protocol §9, §11–12).

One command reproduces the reported values from the run artifacts, so no number is
hand-copied. Inputs are read under ``--root`` (default ``results/v1.5``). When an input
is missing the dependent rows are marked ``"status": "missing_input"``; without
``--allow-missing`` the run exits non-zero and lists what is missing.

Statistics come only from ``scripts.paper_stats`` (fixed seed, Pratt Wilcoxon, paired
bootstrap). The JSON output is deterministic for fixed inputs.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

# Make the project root and the src/ packages importable when run directly (python scripts/paper_numbers.py).
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from scripts.paper_stats import (
    bootstrap_mean_diff,
    bootstrap_median_diff,
    cohen_kappa,
    cv,
    describe,
    holm,
    median_paired_diff,
    percent_agreement,
    rank_biserial,
    wilcoxon_pratt,
    wilson,
)

SETS = ("synthetic", "control", "real")
CONDITIONS = ("baseline", "targeted", "full_rerun", "broadcast", "two_way")
H2C_DIMENSIONS = ("D1_temporal", "D2_budget", "D3_preference", "D4_logistics")


# ── IO helpers ─────────────────────────────────────────────────────────────────

def _read_json(path: Path):
    with open(path) as fh:
        return json.load(fh)


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in open(path) if line.strip()]


def _read_csv(path: Path) -> list[dict]:
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def _read_csv_skipping_comments(path: Path) -> list[dict]:
    """Read a CSV whose first lines may be ``#`` comments (labeling sheets).

    Tolerates a leading BOM and Google-Sheets quoted comment rows (``"..."``),
    which the raw exports carry.
    """
    import io

    lines = [
        line for line in path.read_text(encoding="utf-8-sig").splitlines()
        if line.strip() and not line.lstrip().startswith(("#", '"'))
    ]
    return list(csv.DictReader(io.StringIO("\n".join(lines))))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git_head() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True,
        ).stdout.strip()
    except Exception:
        return "unknown"


# ── Loaders ───────────────────────────────────────────────────────────────────

def load_manifest(root: Path) -> dict | None:
    """query_id → {set, pair_id, gold: [types]}. None when the file is missing."""
    path = root / "query_manifest.csv"
    if not path.exists():
        return None
    out = {}
    for row in _read_csv(path):
        gold = [t.strip() for t in (row.get("gold_conflicts") or "").split(";") if t.strip()]
        out[row["query_id"]] = {
            "set": row.get("set"), "pair_id": row.get("pair_id"), "gold": gold,
        }
    return out


def load_sessions(root: Path, set_name: str) -> list[dict] | None:
    path = root / "runs" / set_name / "sessions.jsonl"
    if not path.exists():
        return None
    return _read_jsonl(path)


def load_failures(root: Path) -> list[dict]:
    path = root / "failures.csv"
    return _read_csv(path) if path.exists() else []


def load_model_manifest_diffs(root: Path):
    path = root / "model_manifest.json"
    if not path.exists():
        return None
    from scripts.model_manifest import compare_snapshots

    doc = _read_json(path)
    snapshots = doc.get("snapshots") or []
    if len(snapshots) < 2:
        return None
    return compare_snapshots(snapshots[0], snapshots[-1])


# ── Declared real-set sensitivity subsets (§13 f88b105; real_set_strata.md) ───

REAL_SUBSET_NAMES = ("S_serpapi_flight", "S_full_real", "S_full_real_geo")


def _as_int(value) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


def _provenance_subsets(root: Path) -> dict[str, list[str]]:
    """Derive the three subsets from ``real_inventory_provenance.csv`` as declared.

    S_serpapi_flight = ``flight_source = serpapi``; S_full_real = serpapi and at least
    one flight and one hotel; S_full_real_geo = S_full_real with matching hotel
    geography. This is the single definition; the strata file is only checked against it.
    """
    rows = _read_csv(root / "real_inventory_provenance.csv")
    serpapi = sorted(r["query_id"] for r in rows
                     if (r.get("flight_source") or "").strip() == "serpapi")
    full = sorted(r["query_id"] for r in rows
                  if (r.get("flight_source") or "").strip() == "serpapi"
                  and _as_int(r.get("n_flights")) >= 1 and _as_int(r.get("n_hotels")) >= 1)
    full_set = set(full)
    geo = sorted(r["query_id"] for r in rows
                 if r["query_id"] in full_set
                 and (r.get("hotel_geography_matches_destination") or "").strip().lower() == "yes")
    return {"S_serpapi_flight": serpapi, "S_full_real": full, "S_full_real_geo": geo}


def _strata_subsets(root: Path) -> dict[str, list[str]]:
    """Read the query lists written in ``real_set_strata.md`` (declared before replay 1)."""
    text = (root / "real_set_strata.md").read_text(encoding="utf-8")
    markers = {
        "S_serpapi_flight": "**S_serpapi_flight (",
        "S_full_real": "**S_full_real (",
        "S_full_real_geo": "**S_full_real_geo (",
    }
    starts = {}
    for name, marker in markers.items():
        idx = text.find(marker)
        if idx < 0:
            raise SystemExit(f"real_set_strata.md: missing the {name} declaration")
        starts[name] = idx
    ends = {
        "S_serpapi_flight": starts["S_full_real"],
        "S_full_real": text.find("\n## ", starts["S_full_real"]),
        "S_full_real_geo": len(text),
    }
    if ends["S_full_real"] < 0:
        ends["S_full_real"] = len(text)
    out = {}
    for name in REAL_SUBSET_NAMES:
        region = text[starts[name]:ends[name]]
        out[name] = sorted(set(re.findall(r"REAL-\d+", region)))
    return out


def load_real_subsets(root: Path) -> dict[str, list[str]]:
    """Derive the declared subsets and assert they equal the strata file (fail loudly)."""
    derived = _provenance_subsets(root)
    declared = _strata_subsets(root)
    for name in REAL_SUBSET_NAMES:
        if derived[name] != declared[name]:
            raise SystemExit(
                f"real-set subset {name} derived from real_inventory_provenance.csv "
                f"({derived[name]}) does not match real_set_strata.md ({declared[name]})"
            )
    return derived


# ── Session keying and §8 drops ───────────────────────────────────────────────

def session_key(s: dict) -> tuple:
    tags = s.get("session_tags") or {}
    return (
        tags.get("query_id") or s.get("query_id"),
        tags.get("condition") or s.get("condition"),
        tags.get("run_index") or s.get("run_index") or 1,
    )


def dropped_queries(failures: list[dict]) -> dict[str, set]:
    """§8: a query whose re-run also failed is dropped from every condition in its set."""
    dropped: dict[str, set] = defaultdict(set)
    for f in failures:
        if str(f.get("rerun_ok", "")).strip().lower() in ("false", "0", "no", ""):
            dropped[f["set"]].add(f["query_id"])
    return dropped


def apply_drops(sessions: list[dict], set_name: str, dropped: dict[str, set]) -> list[dict]:
    kill = dropped.get(set_name, set())
    return [s for s in sessions if session_key(s)[0] not in kill]


# ── Per-session metrics (§7) ──────────────────────────────────────────────────

def final_conflicts(s: dict) -> int:
    return s.get("final_conflict_count", 0)


def _lifecycle(s: dict) -> list[dict]:
    return s.get("conflict_lifecycle") or []


def r1_lifecycle(s: dict) -> list[dict]:
    return [r for r in _lifecycle(s) if r.get("first_seen_round") == 1]


def resolution_rate_conflict(s: dict):
    r1 = r1_lifecycle(s)
    if not r1:
        return None
    return sum(1 for r in r1 if r.get("status") == "resolved") / len(r1)


def introductions(s: dict) -> int:
    return sum(1 for r in _lifecycle(s) if (r.get("first_seen_round") or 1) > 1)


def reopened(s: dict) -> int:
    return sum(1 for r in _lifecycle(s) if r.get("status") == "reopened")


def rounds_to_converge(s: dict):
    return (s.get("convergence_summary") or {}).get("converged_round")


def invocations(s: dict) -> int:
    return s.get("actual_agent_calls", 0)


def hub_calls(s: dict) -> int:
    nodes = s.get("node_durations_s") or {}
    return sum(1 for k in nodes if k.startswith("collaboration_hub"))


def cost_usd(s: dict) -> float:
    return float(s.get("estimated_cost_usd") or 0.0)


def wall_s(s: dict) -> float:
    return float(s.get("duration_s") or 0.0)


def r3_used(s: dict) -> bool:
    return (s.get("round_3_agents_rerun_count") or 0) > 0


# ── Aggregation to the unit of analysis ───────────────────────────────────────

def per_query(sessions: list[dict], metric, agg: str = "median") -> dict:
    """query_id → per-query value (median across runs, or the single replay value)."""
    grouped: dict[str, list] = defaultdict(list)
    for s in sessions:
        value = metric(s)
        if value is not None:
            grouped[session_key(s)[0]].append(value)
    if agg == "median":
        return {q: median(vals) for q, vals in sorted(grouped.items())}
    return {q: vals for q, vals in sorted(grouped.items())}


def real_primary(sessions: list[dict]) -> list[dict]:
    """Real set: run_index 1 is the primary run (§6)."""
    return [s for s in sessions if session_key(s)[2] == 1]


def pair_queries(a: dict, b: dict):
    """Align two per-query dicts on the queries present in both."""
    common = sorted(set(a) & set(b))
    return [a[q] for q in common], [b[q] for q in common], common


def _sessions_by_condition(sessions: list[dict], condition: str) -> list[dict]:
    return [s for s in sessions if session_key(s)[1] == condition]


def _targeted_set_size(s: dict) -> int:
    """Size of the targeted set for a session (§3): a message addressed to all is full."""
    if "all" in (s.get("round_1_message_recipients") or []):
        return 5
    return len(s.get("round_1_agents_targeted") or [])


def _targeted_lt3_queries(sessions: list[dict]) -> list[str]:
    """Queries whose targeted set had < 3 agents in every run (§3 targeting caveat)."""
    sizes: dict[str, list[int]] = defaultdict(list)
    for s in _sessions_by_condition(sessions, "targeted"):
        sizes[session_key(s)[0]].append(_targeted_set_size(s))
    return sorted(q for q, vals in sizes.items() if vals and all(v < 3 for v in vals))


# ── Row builders (one per §9 row) ─────────────────────────────────────────────

def _missing(paths: list[str]) -> dict:
    return {"status": "missing_input", "missing": sorted(paths)}


def _no_data(sources: list[str]) -> dict:
    return {"status": "no_data", "sources": sources}


def row_h1(root: Path, sessions: dict[str, list[dict]], allow_missing: bool) -> dict:
    """H1a / H1c: paired Wilcoxon (targeted < baseline, targeted < broadcast), Holm."""
    missing = [n for n in ("synthetic", "real") if sessions.get(n) is None]
    if missing:
        return _missing([f"runs/{n}/sessions.jsonl" for n in missing])
    out = {"status": "ok", "tests": {}, "holm": None,
           "method": "Paired Wilcoxon signed-rank (Pratt zeros), d = targeted − other, "
                     "alternative='less'; Holm across exactly the 4 confirmatory p-values "
                     "(H1a/H1c × synthetic/real)"}
    pvals = {}
    for set_name, agg in (("synthetic", "median"), ("real", "median")):
        sess = sessions.get(set_name) or []
        if set_name == "real":
            sess = real_primary(sess)
        targeted = per_query(_sessions_by_condition(sess, "targeted"), final_conflicts)
        baseline = per_query(_sessions_by_condition(sess, "baseline"), final_conflicts)
        broadcast = per_query(_sessions_by_condition(sess, "broadcast"), final_conflicts)
        for label, other in (("baseline", baseline), ("broadcast", broadcast)):
            x, y, queries = pair_queries(targeted, other)
            key = f"h1_{'a' if label == 'baseline' else 'c'}_{set_name}"
            if not queries:
                out["tests"][key] = _no_data([f"runs/{set_name}/sessions.jsonl"])
                continue
            res = wilcoxon_pratt(x, y, alternative="less")
            pvals[key] = res.p
            mean_est, mean_lo, mean_hi = bootstrap_mean_diff(x, y, sided="two")
            _, med_lo, med_hi = bootstrap_median_diff(x, y)
            out["tests"][key] = {
                "statistic": res.statistic, "p": res.p, "n": res.n, "n_zero": res.n_zero,
                "n_nonzero": res.n_nonzero, "all_zero": res.all_zero,
                "p_method": res.p_method, "zstatistic": res.zstatistic,
                "queries": queries,
                "median_paired_diff": median_paired_diff(x, y),
                "median_diff_ci95": [med_lo, med_hi],
                "mean_diff": mean_est, "mean_diff_ci95": [mean_lo, mean_hi],
                "rank_biserial": rank_biserial(x, y),
                "arms": {"targeted": describe(x), label: describe(y)},
                "sources": [f"runs/{set_name}/sessions.jsonl"],
            }
    out["holm"] = holm(pvals) if pvals else None
    if out["holm"] is not None:
        for key, test in out["tests"].items():
            if key in out["holm"]:
                test["holm_p"] = out["holm"][key]

    # H1c's hypothesis text also says "at equal or lower cost"; the §9 table
    # operationalised only the conflict test, so the cost half is a descriptive
    # companion (not in the Holm family, no pass flag), using H1b's cost method.
    out["h1_c_cost"] = {
        "method": "Descriptive companion to H1c (not pre-registered in the §9 table, "
                  "not in the Holm family, no pass flag): one-sided paired bootstrap "
                  "(SEED=20261117, n=10000) of mean cost(targeted − broadcast) per query "
                  "(per-query value across runs, exactly H1b's cost_usd term). "
                  "equal_or_lower = one-sided 95% upper bound ≤ 0.",
    }
    for set_name in ("synthetic", "real"):
        sess = sessions.get(set_name) or []
        if set_name == "real":
            sess = real_primary(sess)
        targeted = per_query(_sessions_by_condition(sess, "targeted"), cost_usd)
        broadcast = per_query(_sessions_by_condition(sess, "broadcast"), cost_usd)
        x, y, queries = pair_queries(targeted, broadcast)
        if not queries:
            out["h1_c_cost"][set_name] = _no_data([f"runs/{set_name}/sessions.jsonl"])
            continue
        est, _, upper = bootstrap_mean_diff(x, y, sided="upper")
        _, lo, hi = bootstrap_mean_diff(x, y, sided="two")
        out["h1_c_cost"][set_name] = {
            "estimate": est, "upper": upper, "ci95": [lo, hi],
            "equal_or_lower": upper <= 0,
            "n": len(queries), "queries": queries,
            "arms": {"targeted": describe(x), "broadcast": describe(y)},
            "sources": [f"runs/{set_name}/sessions.jsonl"],
        }
    return out


def row_h1b(root: Path, sessions: dict[str, list[dict]], allow_missing: bool) -> dict:
    """H1b: one-sided paired bootstrap (targeted vs full_rerun), 0.1 margin + quality/cost."""
    if sessions.get("synthetic") is None:
        return _missing(["runs/synthetic/sessions.jsonl"])
    out = {"status": "ok", "margin": 0.1, "tests": {},
           "method": "One-sided paired bootstrap (SEED=20261117, n=10000) of "
                     "mean(targeted − full_rerun); margin 0.1 for final_conflicts and 0 "
                     "for introductions/reopened/invocations/cost"}
    sess = sessions.get("synthetic") or []
    targeted = per_query(_sessions_by_condition(sess, "targeted"), final_conflicts)
    full = per_query(_sessions_by_condition(sess, "full_rerun"), final_conflicts)
    x, y, queries = pair_queries(targeted, full)
    if not queries:
        out["tests"]["final_conflicts"] = _no_data(["runs/synthetic/sessions.jsonl"])
    else:
        est, _, upper = bootstrap_mean_diff(x, y, sided="upper")
        _, lo, hi = bootstrap_mean_diff(x, y, sided="two")
        out["tests"]["final_conflicts"] = {
            "estimate": est, "upper": upper, "ci95": [lo, hi],
            "margin": 0.1, "pass": upper < 0.1,
            "queries": queries,
            "arms": {"targeted": describe(x), "full_rerun": describe(y)},
            "sources": ["runs/synthetic/sessions.jsonl"],
        }
    lt3 = _targeted_lt3_queries(sess)
    overall = out["tests"].get("final_conflicts", {})
    if lt3 and overall.get("estimate") is not None:
        lt3_set = set(lt3)
        rx = {q: v for q, v in targeted.items() if q in lt3_set}
        ry = {q: v for q, v in full.items() if q in lt3_set}
        x, y, queries = pair_queries(rx, ry)
        est, _, upper = bootstrap_mean_diff(x, y, sided="upper")
        out["restricted_lt3"] = {
            "method": "Descriptive restricted check (protocol §3 targeting caveat): "
                      "targeted vs full_rerun final_conflicts on the synthetic queries "
                      "whose targeted set had < 3 agents in every run. No pass flag.",
            "n_queries": len(lt3),
            "queries": lt3,
            "n": len(queries),
            "estimate": est, "upper": upper,
            "identical_to_overall": bool(est == overall.get("estimate")
                                         and upper == overall.get("upper")),
        }
    for label, metric in (("introductions", introductions), ("reopened", reopened),
                          ("invocations", invocations), ("cost_usd", cost_usd)):
        t = per_query(_sessions_by_condition(sess, "targeted"), metric)
        f = per_query(_sessions_by_condition(sess, "full_rerun"), metric)
        tx, fy, queries = pair_queries(t, f)
        if not queries:
            out["tests"][label] = _no_data(["runs/synthetic/sessions.jsonl"])
            continue
        e, _, u = bootstrap_mean_diff(tx, fy, sided="upper")
        _, lo, hi = bootstrap_mean_diff(tx, fy, sided="two")
        out["tests"][label] = {
            "estimate": e, "upper": u, "ci95": [lo, hi], "pass": u < 0,
            "queries": queries,
            "arms": {"targeted": describe(tx), "full_rerun": describe(fy)},
            "sources": ["runs/synthetic/sessions.jsonl"],
        }
    return out


def row_h1d(root: Path, sessions: dict[str, list[dict]], allow_missing: bool) -> dict:
    """H1d: two-sided bootstrap on cost (targeted − baseline) + per-node wall time."""
    if sessions.get("synthetic") is None:
        return _missing(["runs/synthetic/sessions.jsonl"])
    out = {"status": "ok", "cost": None, "node_wall_time": {},
           "method": "Two-sided paired bootstrap of mean cost(targeted − baseline); "
                     "per-node wall time is the median across targeted synthetic sessions"}
    sess = sessions.get("synthetic") or []
    targeted = per_query(_sessions_by_condition(sess, "targeted"), cost_usd)
    baseline = per_query(_sessions_by_condition(sess, "baseline"), cost_usd)
    x, y, queries = pair_queries(targeted, baseline)
    if not queries:
        out["cost"] = _no_data(["runs/synthetic/sessions.jsonl"])
    else:
        est, lo, hi = bootstrap_mean_diff(x, y, sided="two")
        baseline_mean = (sum(y) / len(y)) if y else 0.0
        out["cost"] = {
            "estimate": est, "lo": lo, "hi": hi,
            "relative_pct": (est / baseline_mean * 100.0) if baseline_mean else None,
            "arms": {"targeted": describe(x), "baseline": describe(y)},
            "queries": queries,
            "includes_zero_or_below": lo <= 0,
            "sources": ["runs/synthetic/sessions.jsonl"],
        }
    node_totals: dict[str, dict] = {}
    for condition in CONDITIONS:
        rows = _sessions_by_condition(sess, condition)
        nodes = defaultdict(list)
        for s in rows:
            for k, v in (s.get("node_durations_s") or {}).items():
                nodes[k].append(v)
        node_totals[condition] = {k: median(v) for k, v in sorted(nodes.items())}
    out["node_wall_time"] = node_totals
    return out


def row_h2a(root: Path, sessions: dict[str, list[dict]], allow_missing: bool) -> dict:
    """H2a: pooled targeted synthetic resolution rate (Wilson), introductions = 0."""
    if sessions.get("synthetic") is None:
        return _missing(["runs/synthetic/sessions.jsonl"])
    sess = _sessions_by_condition(sessions.get("synthetic") or [], "targeted")
    resolved = sum(len([r for r in r1_lifecycle(s) if r.get("status") == "resolved"]) for s in sess)
    r1_total = sum(len(r1_lifecycle(s)) for s in sess)
    intro_total = sum(introductions(s) for s in sess)
    rate = wilson(resolved, r1_total) if r1_total else None
    return {
        "status": "ok",
        "method": "Pooled over all targeted synthetic sessions and runs: R1 conflicts "
                  "resolved / R1 conflicts, Wilson 95% CI; pass ≥ 0.97 and introductions = 0",
        "resolved": resolved, "r1_total": r1_total,
        "wilson": rate,
        "introductions_total": intro_total,
        "pass": (rate is not None and rate[0] >= 0.97 and intro_total == 0),
        "sources": ["runs/synthetic/sessions.jsonl"],
    }


def row_h2b(root: Path, sessions: dict[str, list[dict]], allow_missing: bool) -> dict:
    """H2b: real unresolved-reason distribution (Wilson) and 100% classifiable."""
    if sessions.get("real") is None:
        return _missing(["runs/real/sessions.jsonl"])
    sess = [s for s in (sessions.get("real") or [])
            if session_key(s)[1] != "baseline" and session_key(s)[2] == 1]
    reasons: dict[str, int] = defaultdict(int)
    unresolved_total = 0
    for s in sess:
        counts = s.get("unresolved_reason_counts") or {}
        for reason, n in counts.items():
            if n:
                reasons[reason] += n
                unresolved_total += n
    rate = {r: wilson(n, unresolved_total) for r, n in sorted(reasons.items())} if unresolved_total else {}
    classifiable = sum(n for r, n in reasons.items() if r and r not in ("", "unknown"))
    return {
        "status": "ok",
        "method": "Real run_index 1, every condition except baseline: per-reason Wilson CIs "
                  "over unresolved conflicts; classifiable fraction must be 1.0",
        "unresolved_total": unresolved_total,
        "reasons": {r: {"count": n, "wilson": rate[r]} for r, n in sorted(reasons.items())},
        "classifiable_fraction": (classifiable / unresolved_total) if unresolved_total else None,
        "pass": bool(unresolved_total == 0 or (classifiable / unresolved_total) == 1.0),
        "sources": ["runs/real/sessions.jsonl"],
    }


def row_h2c(root: Path, allow_missing: bool) -> dict:
    """H2c: coherence audit from the author/rater score sheets (§11)."""
    author_path = root / "h2c" / "author" / "author_scores.csv"
    rater_path = root / "h2c" / "rater" / "rater_scores.csv"
    rater2_path = root / "h2c" / "rater" / "rater_scores_round2.csv"
    key_path = root / "h2c" / "KEY_DO_NOT_SHARE.csv"
    if not all(p.exists() for p in (author_path, rater_path, key_path)):
        return _missing(["h2c/author/author_scores.csv", "h2c/rater/rater_scores.csv"])
    author = _read_csv(author_path)
    rater = _read_csv(rater_path)
    rater2 = _read_csv(rater2_path) if rater2_path.exists() else []

    def assessable(rows):
        return [r for r in rows
                if all(r.get(d) != "U" for d in H2C_DIMENSIONS)]

    a_assess = assessable(author)
    fully = sum(1 for r in a_assess if str(r.get("fully_coherent", "")).upper() == "Y")
    rate = (fully / len(a_assess)) if a_assess else None
    u_rate = (sum(1 for r in author if any(r.get(d) == "U" for d in H2C_DIMENSIONS))
              / len(author)) if author else None

    # U-as-coherent variant: treat U as passing.
    def no_f(rows):
        return [r for r in rows if not any(r.get(d) == "F" for d in H2C_DIMENSIONS)]
    u_as_coherent = (len(no_f(author)) / len(author)) if author else None

    author_by_id = {r.get("plan_id"): r for r in author}

    def agreements(rater_rows):
        out = {}
        for d in H2C_DIMENSIONS + ("fully_coherent",):
            pairs = [(author_by_id[r["plan_id"]].get(d), r.get(d))
                     for r in rater_rows if r.get("plan_id") in author_by_id]
            a_vals = [p[0] for p in pairs]
            b_vals = [p[1] for p in pairs]
            out[d] = {
                "percent_agreement": percent_agreement(a_vals, b_vals),
                "cohen_kappa": cohen_kappa(a_vals, b_vals),
            }
        return out

    def contingency(agr):
        return any((agr[d]["percent_agreement"] or 0.0) < 0.80 for d in H2C_DIMENSIONS)

    rounds = {}
    rounds["round1"] = {"n_plans": len(rater), "double_scored": agreements(rater)}
    rounds["round1"]["contingency_triggered"] = contingency(rounds["round1"]["double_scored"])
    if rater2:
        rounds["round2"] = {"n_plans": len(rater2), "double_scored": agreements(rater2)}
        rounds["round2"]["contingency_triggered"] = contingency(rounds["round2"]["double_scored"])
        combined = rater + rater2
        rounds["combined"] = {"n_plans": len(combined), "double_scored": agreements(combined)}
        rounds["combined"]["contingency_triggered"] = contingency(rounds["combined"]["double_scored"])

    # Post hoc (not pre-registered): the H2c verdict's dependence on D1.
    excl_d1_k = len([r for r in author
                     if not any(r.get(d) == "F" for d in H2C_DIMENSIONS[1:])])
    post_hoc = {
        "fully_coherent_rate_excluding_d1": (excl_d1_k / len(author)) if author else None,
        "fully_coherent_k_excluding_d1": excl_d1_k if author else None,
        "fully_coherent_n_excluding_d1": len(author) if author else None,
        "fully_coherent_wilson_excluding_d1": wilson(excl_d1_k, len(author)) if author else None,
        "f_counts": {d: sum(1 for r in author if r.get(d) == "F") for d in H2C_DIMENSIONS},
    }

    return {
        "status": "ok",
        "method": "fully coherent = no F among D1–D4; assessable = no U; "
                  "threshold 0.90 on assessable plans; agreement/κ per double-scoring "
                  "round and combined (rounds.round1/round2/combined); "
                  "post_hoc_sensitivity is post hoc (excluding D1, per-dimension F counts)",
        "author_n": len(author), "assessable_n": len(a_assess),
        "fully_coherent_rate": rate, "threshold": 0.90,
        "fully_coherent_k": fully, "fully_coherent_n": len(a_assess),
        "fully_coherent_wilson": wilson(fully, len(a_assess)) if a_assess else None,
        "pass": rate is not None and rate >= 0.90,
        "u_rate": u_rate, "u_as_coherent": u_as_coherent,
        "rounds": rounds,
        "double_scored": rounds["round1"]["double_scored"],
        "contingency_triggered": rounds["round1"]["contingency_triggered"],
        "post_hoc_sensitivity": post_hoc,
        "sources": ["h2c/author/author_scores.csv", "h2c/rater/rater_scores.csv",
                    "h2c/rater/rater_scores_round2.csv"],
    }


def _h3a_signature(s: dict) -> tuple:
    r1_fps = tuple(sorted(r.get("fingerprint") for r in r1_lifecycle(s)))
    final = tuple(sorted((r.get("fingerprint"), r.get("status")) for r in _lifecycle(s)))
    return (
        tuple(sorted(s.get("round_1_conflict_types") or [])),
        r1_fps,
        tuple(sorted(s.get("round_1_message_recipients") or [])),
        tuple(sorted(s.get("round_2_agents_rerun") or [])),
        tuple(sorted(s.get("round_3_agents_rerun") or [])),
        final,
    )


def row_h3a(root: Path, sessions: dict[str, list[dict]], allow_missing: bool) -> dict:
    """H3a: real replay determinism across run_index 1..3 (exact-match %)."""
    if sessions.get("real") is None:
        return _missing(["runs/real/sessions.jsonl"])
    by_query_cond: dict[tuple, list[dict]] = defaultdict(list)
    for s in sessions.get("real") or []:
        qid, cond, _ = session_key(s)
        by_query_cond[(qid, cond)].append(s)
    mismatches = []
    matched = 0
    for key, rows in sorted(by_query_cond.items()):
        runs = sorted(rows, key=lambda s: session_key(s)[2])
        if len(runs) < 2:
            continue
        sigs = [_h3a_signature(s) for s in runs]
        if all(sig == sigs[0] for sig in sigs):
            matched += 1
        else:
            mismatches.append({"query_id": key[0], "condition": key[1], "runs": len(runs)})
    total = len(by_query_cond)
    return {
        "status": "ok",
        "method": "Exact match across run_index 1..3 of R1 types/fingerprints, "
                  "round_1_message_recipients, re-run sets and the final lifecycle set",
        "pairs": total, "exact": matched, "mismatched": mismatches,
        "exact_pct": (matched / total) if total else None,
        "wilson": wilson(matched, total) if total else None,
        "pass": total > 0 and matched == total,
        "sources": ["runs/real/sessions.jsonl"],
    }


COMPONENT_AGENT = {
    "flight_agent": "flight", "hotel_agent": "hotel", "experience_agent": "experience",
    "weather_agent": "weather", "visa_safety_agent": "visa_safety",
    "critique_flight": "flight", "critique_hotel": "hotel",
}
NON_CONFLICT_COMPONENTS = {"intent_parser", "itinerary_builder", "option_generator",
                           "collaboration_hub_narrative", "collaboration_hub_llm_detector"}


def _involved_agents(s: dict) -> set:
    from agents.conflicts import CONFLICT_RESOLVER

    involved: set = set()
    for r in _lifecycle(s):
        involved.update(r.get("agents") or [])
        resolver = CONFLICT_RESOLVER.get(r.get("type", ""))
        if resolver:
            involved.add(resolver)
    return involved


def row_h3b(root: Path, sessions: dict[str, list[dict]], allow_missing: bool) -> dict:
    """H3b: per-component cost CV across replays; variance from non-conflict components."""
    if sessions.get("real") is None:
        return _missing(["runs/real/sessions.jsonl"])
    sess = sessions.get("real") or []
    by_query_cond: dict[tuple, list[dict]] = defaultdict(list)
    for s in sess:
        qid, cond, _ = session_key(s)
        by_query_cond[(qid, cond)].append(s)

    comps: dict[str, list] = defaultdict(list)
    variance_non_conflict = variance_total = 0.0
    for key, rows in by_query_cond.items():
        if len(rows) < 2:
            continue
        involved = _involved_agents(rows[0])
        comp_costs: dict[str, list] = defaultdict(list)
        for s in rows:
            for comp, usage in (s.get("per_component_usage") or {}).items():
                comp_costs[comp].append(float(usage.get("cost_usd") or 0.0))
        for comp, costs in comp_costs.items():
            comps[comp].extend(costs)
            v = _variance(costs)
            variance_total += v
            agent = COMPONENT_AGENT.get(comp, comp)
            if comp in NON_CONFLICT_COMPONENTS or agent not in involved:
                variance_non_conflict += v
    share = (variance_non_conflict / variance_total) if variance_total else None
    return {
        "status": "ok",
        "method": "Per-component CV of cost across replays; share of Σ per-component "
                  "sample variance from non-conflict components; covariance ignored",
        "component_cv": {c: cv(vals) for c, vals in sorted(comps.items())},
        "variance_share_non_conflict": share,
        "pass": share is not None and share >= 0.80,
        "sources": ["runs/real/sessions.jsonl"],
    }


def _variance(values) -> float:
    if len(values) < 2:
        return 0.0
    m = sum(values) / len(values)
    return sum((v - m) ** 2 for v in values) / (len(values) - 1)


def _precision_recall(predicted: dict, gold: dict, types) -> dict:
    out = {}
    for t in types:
        tp = sum(1 for q in gold if t in gold[q] and t in predicted.get(q, set()))
        fp = sum(1 for q in gold if t in predicted.get(q, set()) and t not in gold[q])
        fn = sum(1 for q in gold if t in gold[q] and t not in predicted.get(q, set()))
        out[t] = {
            "tp": tp, "fp": fp, "fn": fn,
            "precision": wilson(tp, tp + fp) if tp + fp else None,
            "recall": wilson(tp, tp + fn) if tp + fn else None,
        }
    return out


def _overall_recall(pr: dict):
    tp = sum(v["tp"] for v in pr.values())
    fn = sum(v["fn"] for v in pr.values())
    return tp / (tp + fn) if tp + fn else None


def _resolver_agent(conflict_type: str):
    from agents.conflicts import CONFLICT_RESOLVER

    return CONFLICT_RESOLVER.get(conflict_type)


_AGENT_COMPONENT = {"flight": "flight_agent", "hotel": "hotel_agent", "experience": "experience_agent"}


def _mean_per_call_cost(sessions: list[dict], agent: str):
    """Mean per-call cost of an agent across sessions (component cost ÷ calls)."""
    component = _AGENT_COMPONENT.get(agent)
    if component is None:
        return None
    per_call = []
    for s in sessions:
        usage = (s.get("per_component_usage") or {}).get(component)
        if not usage:
            continue
        calls = 1
        if agent in (s.get("round_2_agents_rerun") or []):
            calls += 1
        if agent in (s.get("round_3_agents_rerun") or []):
            calls += 1
        per_call.append(float(usage.get("cost_usd") or 0.0) / calls)
    return median(per_call) if per_call else None


def row_h4(root: Path, manifest, sessions: dict[str, list[dict]], allow_missing: bool) -> dict:
    """H4: rules vs LLM precision/recall on synthetic, controls and probes."""
    missing = []
    if manifest is None:
        missing.append("query_manifest.csv")
    if sessions.get("synthetic") is None:
        missing.append("runs/synthetic/sessions.jsonl")
    if missing:
        return _missing(missing)

    synthetic_sessions = sessions.get("synthetic") or []
    control_sessions = sessions.get("control")
    probes_path = root / "rq4_probes.json"
    iso_path = root / "rq4" / "isolation.json"
    ship_path = root / "rq4" / "shipped.json"

    types = ["location_mismatch", "timing_inefficiency", "weather_activity_mismatch"]
    probe_types = types + ["checkin_impossible", "budget_violation", "visa_timing",
                           "preference_mismatch"]
    out: dict = {
        "status": "ok",
        "method": "H4 synthetic: majority vote of R1 rule types across all conditions "
                  "and runs (R1 precedes refinement, so it is condition-independent)",
        "rules": {}, "llm": {}, "self_consistency": None,
        "self_consistency_k": None, "self_consistency_n": None,
        "self_consistency_wilson": None,
        "recall_gain": {}, "fp_rerun_cost_usd": None, "detector_cost_usd": None,
        "detector_cost_note": None,
    }

    # Rules on synthetic (majority vote across runs vs manifest gold).
    by_query: dict[str, list] = defaultdict(list)
    for s in synthetic_sessions:
        by_query[session_key(s)[0]].append(set(s.get("round_1_conflict_types") or []))
    predicted, gold = {}, {}
    for qid, type_sets in sorted(by_query.items()):
        votes = Counter(t for ts in type_sets for t in ts)
        predicted[qid] = {t for t, c in votes.items() if c > len(type_sets) / 2}
        gold[qid] = set(manifest.get(qid, {}).get("gold") or [])
    out["rules"]["synthetic"] = _precision_recall(predicted, gold, types)

    # Rules on controls (gold none → spurious fires, per session and per query).
    if control_sessions is None:
        out["rules"]["controls"] = {"status": "missing_input"}
    else:
        fire_counts = Counter(
            t for s in control_sessions for t in (s.get("round_1_conflict_types") or [])
        )
        spurious_sessions = sum(1 for s in control_sessions if s.get("round_1_conflict_types"))
        fired_queries = {session_key(s)[0] for s in control_sessions
                         if s.get("round_1_conflict_types")}
        control_queries = len({session_key(s)[0] for s in control_sessions})
        out["rules"]["controls"] = {
            "spurious_sessions": spurious_sessions,
            "spurious_queries": len(fired_queries),
            "n_sessions": len(control_sessions),
            "n_queries": control_queries,
            "spurious_sessions_wilson": (wilson(spurious_sessions, len(control_sessions))
                                         if control_sessions else None),
            "spurious_queries_wilson": (wilson(len(fired_queries), control_queries)
                                        if control_queries else None),
            "per_type_fires": dict(sorted(fire_counts.items())),
            "pass": spurious_sessions == 0,
        }

    if not probes_path.exists():
        out["llm"] = {"status": "missing_input"}
        return out

    probes = _read_json(probes_path)
    probe_gold = {p["id"]: set(p.get("gold") or []) for p in probes["probes"]}
    report_rules, report_llm, validated_lists = {}, {}, {}
    ship_report = None
    for label, path in (("isolation", iso_path), ("shipped", ship_path)):
        if not path.exists():
            out["llm"][label] = {"status": "missing_input"}
            out["rules"].setdefault(label, {"status": "missing_input"})
            continue
        report = _read_json(path)
        if label == "shipped":
            ship_report = report
        rules_pred, llm_pred, valid_list = {}, {}, {}
        consistency_total = consistent = 0
        for res in report.get("results", []):
            rules_pred[res["probe"]] = {r["type"] for r in res.get("rules", [])}
            if label == "isolation":
                runs = res.get("llm_runs", [{}])
                run1 = runs[0].get("candidates", []) if runs else []
                run2 = runs[1].get("candidates", []) if len(runs) > 1 else []
                llm_pred[res["probe"]] = {c["type"] for c in run1}
                consistency_total += 1
                if {c["type"] for c in run1} == {c["type"] for c in run2}:
                    consistent += 1
            else:
                llm_pred[res["probe"]] = {
                    c.get("type", c.get("conflict_type")) for c in res.get("candidates", [])
                }
                valid_list[res["probe"]] = [v["type"] for v in res.get("validated", [])]
        out["rules"][label] = _precision_recall(rules_pred, probe_gold, probe_types)
        out["llm"][label] = _precision_recall(llm_pred, probe_gold, probe_types)
        report_rules[label] = rules_pred
        report_llm[label] = llm_pred
        validated_lists[label] = valid_list
        if label == "isolation":
            out["self_consistency"] = (consistent / consistency_total) if consistency_total else None
            out["self_consistency_k"] = consistent
            out["self_consistency_n"] = consistency_total
            out["self_consistency_wilson"] = (wilson(consistent, consistency_total)
                                              if consistency_total else None)

    if ship_report is not None:
        # §12.2 single-call precision. The shipped report keeps only the union of the
        # llm_detector_repetitions candidates per probe, so a single call cannot be
        # recovered; report it unavailable rather than approximate.
        out["llm"]["shipped_single_call"] = {
            "method": "Descriptive (§12.2). A single call would be repetition 1 of "
                      "llm_detector_repetitions, with the mean across repetitions "
                      "alongside the union precision.",
            "available": False,
            "reason": "The shipped report (results/v1.5/rq4/shipped.json) stores only "
                      "the union of the llm_detector_repetitions candidates per probe "
                      "(the `candidates` field = the hub's llm_candidate_conflicts); "
                      "per-repetition candidate lists are not retained, so single-call "
                      "precision cannot be computed without approximating.",
        }

        # §12.2 rule-validation rejection rate. Rejected = candidates with no
        # deterministic validator (the shipped report's `unverified` list, i.e. the
        # hub's unverified_llm_conflicts); n = all LLM candidates (`candidates`).
        rejected_by_type: Counter = Counter()
        candidates_by_type: Counter = Counter()
        total_candidates = total_rejected = 0
        for res in ship_report.get("results", []):
            for c in res.get("candidates", []):
                candidates_by_type[c.get("conflict_type", "?")] += 1
                total_candidates += 1
            for u in res.get("unverified", []):
                rejected_by_type[u.get("type", "?")] += 1
                total_rejected += 1

        def _rv_entry(k: int, n: int) -> dict:
            return {"rejected": k, "candidates": n,
                    "rate": (k / n) if n else None,
                    "wilson": wilson(k, n) if n else None}

        rv_per_type = {
            t: _rv_entry(rejected_by_type.get(t, 0), candidates_by_type.get(t, 0))
            for t in probe_types
        }
        rv_per_type["other"] = _rv_entry(
            total_rejected - sum(rejected_by_type.get(t, 0) for t in probe_types),
            total_candidates - sum(candidates_by_type.get(t, 0) for t in probe_types),
        )
        out["llm"]["shipped_rule_validation"] = {
            "method": "Descriptive (§12.2). Rejected = candidates rejected by rule "
                      "validation: the shipped report's `unverified` list (the hub's "
                      "`unverified_llm_conflicts`; no deterministic validator accepted "
                      "them). n = all LLM candidates = the shipped report's `candidates` "
                      "(the hub's `llm_candidate_conflicts`, the union of "
                      "llm_detector_repetitions). Per type groups candidates by their "
                      "own `conflict_type`; the seven canonical probe types are listed "
                      "separately and every other candidate type is pooled as `other` "
                      "(it has no deterministic validator).",
            "rejected": total_rejected, "candidates": total_candidates,
            "rate": (total_rejected / total_candidates) if total_candidates else None,
            "wilson": (wilson(total_rejected, total_candidates)
                       if total_candidates else None),
            "per_type": rv_per_type,
        }

    # Recall gain: isolation = recall(LLM run 1) − recall(rules);
    # shipped = recall(rules ∪ validated) − recall(rules) (only validated candidates route).
    if "isolation" in report_llm and "isolation" in report_rules:
        base = out["rules"]["isolation"]
        llm = out["llm"]["isolation"]
        out["recall_gain"]["isolation"] = {
            "overall": _overall_recall(llm) - _overall_recall(base)
            if _overall_recall(llm) is not None and _overall_recall(base) is not None else None,
            "per_type": {
                t: (llm[t]["recall"][0] - base[t]["recall"][0])
                if llm.get(t, {}).get("recall") and base.get(t, {}).get("recall") else None
                for t in probe_types
            },
        }
    if "shipped" in report_rules and "shipped" in validated_lists:
        combined = {
            q: report_rules["shipped"][q] | set(validated_lists["shipped"].get(q, []))
            for q in report_rules["shipped"]
        }
        combined_pr = _precision_recall(combined, probe_gold, probe_types)
        base = out["rules"]["shipped"]
        out["recall_gain"]["shipped"] = {
            "overall": _overall_recall(combined_pr) - _overall_recall(base)
            if _overall_recall(combined_pr) is not None and _overall_recall(base) is not None else None,
        }

        # FP re-run cost: validated candidates not in gold × the resolver's mean per-call cost.
        target = _sessions_by_condition(synthetic_sessions, "targeted")
        cost_map = {a: _mean_per_call_cost(target, a) for a in ("flight", "hotel", "experience")}
        fp_total = 0.0
        no_resolver = 0
        for probe, type_list in validated_lists["shipped"].items():
            for t in type_list:
                if t in probe_gold.get(probe, set()):
                    continue
                agent = _resolver_agent(t)
                if agent is None:
                    no_resolver += 1
                    continue
                cost = cost_map.get(agent)
                if cost is not None:
                    fp_total += cost
        out["fp_rerun_cost_usd"] = {
            "total": fp_total,
            "no_resolver_count": no_resolver,
            "method": "Σ over shipped validated candidates not in gold of the resolver "
                      "agent's mean per-call cost (component cost ÷ the agent's calls per "
                      "session, median across targeted synthetic sessions)",
        }

    detector_costs = [
        float((s.get("per_component_usage") or {}).get("collaboration_hub_llm_detector", {}).get("cost_usd") or 0.0)
        for s in synthetic_sessions
        if "collaboration_hub_llm_detector" in (s.get("per_component_usage") or {})
    ]
    out["detector_cost_usd"] = median(detector_costs) if detector_costs else None
    if detector_costs:
        out["detector_cost_note"] = (
            "Median per-session cost of the in-hub LLM candidate detector "
            "(`per_component_usage['collaboration_hub_llm_detector'].cost_usd`) "
            "across the synthetic sessions that logged it."
        )
    else:
        out["detector_cost_note"] = (
            "No detector cost is available: the in-hub LLM candidate detector is off "
            "by default (VOYAGER_ENABLE_LLM_CONFLICT_CANDIDATES=0) and was not enabled "
            "for the benchmark runs, so no session logs the "
            "`collaboration_hub_llm_detector` component in `per_component_usage`. The "
            "only detector usage recorded is the standalone RQ4 evaluation "
            "(results/v1.5/rq4/shipped.json), which is not a per-session benchmark cost."
        )

    return out


def row_h5(root: Path, sessions: dict[str, list[dict]], allow_missing: bool) -> dict:
    """H5 (exploratory): two_way vs targeted on reopened and r3_used."""
    if sessions.get("synthetic") is None:
        return _missing(["runs/synthetic/sessions.jsonl"])
    sess = sessions.get("synthetic") or []
    two = per_query(_sessions_by_condition(sess, "two_way"), final_conflicts)
    targeted = per_query(_sessions_by_condition(sess, "targeted"), final_conflicts)
    out = {"status": "ok", "tests": {},
           "method": "Exploratory; not in Holm. Paired Wilcoxon (alternative='greater') "
                     "on reopened and r3_used; final_conflicts_not_lower is the median check"}
    for label, metric in (("reopened", reopened), ("r3_used", lambda s: int(r3_used(s)))):
        t = per_query(_sessions_by_condition(sess, "two_way"), metric)
        g = per_query(_sessions_by_condition(sess, "targeted"), metric)
        x, y, queries = pair_queries(t, g)
        if not queries:
            out["tests"][label] = _no_data(["runs/synthetic/sessions.jsonl"])
            continue
        res = wilcoxon_pratt(x, y, alternative="greater")
        _, med_lo, med_hi = bootstrap_median_diff(x, y)
        out["tests"][label] = {
            "statistic": res.statistic, "p": res.p, "n": res.n, "n_zero": res.n_zero,
            "n_nonzero": res.n_nonzero, "p_method": res.p_method,
            "zstatistic": res.zstatistic, "queries": queries,
            "median_paired_diff": median_paired_diff(x, y),
            "median_diff_ci95": [med_lo, med_hi],
            "rank_biserial": rank_biserial(x, y),
            "arms": {"two_way": describe(x), "targeted": describe(y)},
        }
    tx, gx, _ = pair_queries(two, targeted)
    out["final_conflicts_not_lower"] = median(tx) >= median(gx) if tx else None
    out["final_conflicts_medians"] = (
        {"two_way": median(tx), "targeted": median(gx)} if tx else None
    )
    out["sources"] = ["runs/synthetic/sessions.jsonl"]
    return out


DESCRIPTIVE_METRICS = {
    "final_conflicts": final_conflicts,
    "introductions": introductions,
    "reopened": reopened,
    "invocations": invocations,
    "hub_calls": hub_calls,
    "cost_usd": cost_usd,
    "wall_s": wall_s,
}


def row_descriptives(root: Path, sessions: dict[str, list[dict]], allow_missing: bool) -> dict:
    """Per-condition descriptive tables (no test, no pass flag; protocol §7 metrics).

    Descriptive only, so no new confirmatory claim: each set × condition gets the query
    and session counts, the mean R1 conflicts per session, the share of sessions that used
    R3, and ``describe()`` of the per-query values (same median-across-runs aggregation as
    the H1 rows) for the §7 metrics. Each set also carries ``paired_vs_baseline``: the
    mean paired per-query difference vs baseline for final_conflicts and cost_usd with a
    two-sided 95% paired bootstrap CI, plus the condition's mean invocations. The per-query
    values are embedded so the paper tables and figure CSVs can be rebuilt from the JSON
    alone.
    """
    missing = [f"runs/{n}/sessions.jsonl" for n in ("synthetic", "real")
               if sessions.get(n) is None]
    if missing:
        return _missing(missing)
    out = {
        "status": "ok",
        "method": "Descriptive only (no hypothesis test, no pass flag): per-condition "
                  "summaries of the §7 metrics. Per-query values use the same median-"
                  "across-runs aggregation as the H1 rows; real uses run_index 1 "
                  "(real_primary). r3_used_share is the share of sessions. "
                  "paired_vs_baseline is the two-sided 95% paired bootstrap of the mean "
                  "per-query difference (condition − baseline).",
        "sets": {},
    }
    for set_name in ("synthetic", "real"):
        sess = sessions.get(set_name) or []
        if set_name == "real":
            sess = real_primary(sess)
        conditions = {}
        per_query_by_condition: dict[str, dict] = {}
        for condition in CONDITIONS:
            rows = _sessions_by_condition(sess, condition)
            if not rows:
                conditions[condition] = _no_data([f"runs/{set_name}/sessions.jsonl"])
                continue
            query_ids = sorted({session_key(s)[0] for s in rows})
            per_query_values = {
                name: per_query(rows, metric) for name, metric in DESCRIPTIVE_METRICS.items()
            }
            per_query_by_condition[condition] = per_query_values
            r1_counts = [len(r1_lifecycle(s)) for s in rows]
            entry = {
                "n_queries": len(query_ids),
                "n_sessions": len(rows),
                "mean_r1_conflicts_per_session": sum(r1_counts) / len(r1_counts),
                "r3_used_share": sum(1 for s in rows if r3_used(s)) / len(rows),
            }
            for name, values in per_query_values.items():
                entry[name] = describe(list(values.values()))
            entry["per_query"] = {
                q: {name: values.get(q) for name, values in per_query_values.items()}
                for q in query_ids
            }
            conditions[condition] = entry

        paired = {}
        baseline_pq = per_query_by_condition.get("baseline")
        if baseline_pq is not None:
            for condition in CONDITIONS:
                if condition == "baseline":
                    continue
                cond_pq = per_query_by_condition.get(condition)
                if cond_pq is None:
                    continue
                entry = {}
                for metric in ("final_conflicts", "cost_usd"):
                    x, y, _ = pair_queries(cond_pq[metric], baseline_pq[metric])
                    if not x:
                        continue
                    est, lo, hi = bootstrap_mean_diff(x, y, sided="two")
                    entry[metric] = {"mean_diff": est, "ci_lo": lo, "ci_hi": hi}
                entry["mean_invocations"] = (conditions[condition].get("invocations") or {}).get("mean")
                paired[condition] = entry
        conditions["paired_vs_baseline"] = paired
        out["sets"][set_name] = conditions
    return out


def _resolution_block(rows: list[dict]) -> dict:
    """Resolution per query-session and per query for one set × condition (§7)."""
    conflicted_sessions = [s for s in rows if (s.get("round_1_conflict_count") or 0) >= 1]
    resolved_sessions = [s for s in conflicted_sessions if final_conflicts(s) == 0]
    q_r1 = per_query(rows, lambda s: s.get("round_1_conflict_count") or 0)
    q_fc = per_query(rows, final_conflicts)
    conflicted_q = sorted(q for q, v in q_r1.items() if v >= 1)
    resolved_q = sorted(q for q in conflicted_q if q_fc.get(q, 1) == 0)
    return {
        "per_session": {
            "n": len(conflicted_sessions), "k": len(resolved_sessions),
            "rate": (len(resolved_sessions) / len(conflicted_sessions))
                    if conflicted_sessions else None,
            "wilson": wilson(len(resolved_sessions), len(conflicted_sessions)),
        },
        "per_query": {
            "n": len(conflicted_q), "k": len(resolved_q),
            "rate": (len(resolved_q) / len(conflicted_q)) if conflicted_q else None,
            "wilson": wilson(len(resolved_q), len(conflicted_q)),
            "queries": conflicted_q,
        },
    }


def _rounds_block(rows: list[dict]) -> dict:
    """Session counts by ``convergence_summary.converged_round`` (§7).

    ``converged_round`` is "the earliest round after which no Round-1 conflict remains"
    (``agents/conflicts.py``); conflicts introduced after Round 1 are not counted, so
    ``sessions_with_introductions`` is reported alongside from the existing
    ``introductions`` metric.
    """
    counts = {"r1": 0, "r2": 0, "r3": 0, "not_converged": 0}
    for s in rows:
        r = rounds_to_converge(s)
        if r == 1:
            counts["r1"] += 1
        elif r == 2:
            counts["r2"] += 1
        elif r == 3:
            counts["r3"] += 1
        else:
            counts["not_converged"] += 1
    n = len(rows)
    return {"n": n, **counts,
            "sessions_with_introductions": sum(1 for s in rows if introductions(s) >= 1),
            "shares": {k: (v / n if n else None) for k, v in counts.items()}}


def row_convergence(root: Path, sessions: dict[str, list[dict]], allow_missing: bool) -> dict:
    """Protocol §7 metrics not previously reported: resolution_rate_query and
    rounds_to_converge, for synthetic / real (run_index 1) / control × every condition.

    Descriptive only: no test, no pass flag, no confirmatory claim. A conflicted
    query-session has ≥ 1 R1 conflict and is resolved when it ends with 0 final
    conflicts; the per-query version uses the median-across-runs aggregation (the single
    replay value for real), consistent with §6's unit of analysis.
    """
    missing = [f"runs/{n}/sessions.jsonl" for n in ("synthetic", "real", "control")
               if sessions.get(n) is None]
    if missing:
        return _missing(missing)
    out = {
        "status": "ok",
        "method": "Descriptive only (protocol §7; no test, no pass flag). "
                  "resolution_rate_query: conflicted = ≥ 1 R1 conflict, resolved = 0 "
                  "final conflicts; per_session counts sessions, per_query uses the "
                  "median-across-runs aggregation (real = run_index 1 via real_primary). "
                  "rounds_to_converge: sessions by convergence_summary.converged_round, "
                  "\"the earliest round after which no Round-1 conflict remains\"; "
                  "conflicts introduced after Round 1 are not counted.",
        "resolution_rate_query": {
            "method": "Descriptive (protocol §7). Conflicted query-session = ≥ 1 R1 "
                      "conflict; resolved = final_conflicts 0. Wilson 95% CI. "
                      "per_query: conflicted query = per-query median R1 conflicts ≥ 1, "
                      "resolved = per-query final_conflicts 0, which does count "
                      "conflicts introduced after Round 1.",
            "sets": {},
        },
        "rounds_to_converge": {
            "method": "Descriptive (protocol §7). Counts and shares of sessions by "
                      "convergence_summary.converged_round, defined by "
                      "agents/conflicts.py as \"the earliest round after which no "
                      "Round-1 conflict remains\"; conflicts introduced after Round 1 "
                      "are not counted. sessions_with_introductions counts sessions "
                      "with ≥ 1 post-Round-1 introduction (the existing introductions "
                      "metric). The resolution_rate_query columns instead use "
                      "final_conflicts = 0, which does count introductions.",
            "sets": {},
        },
    }
    for set_name in ("synthetic", "real", "control"):
        sess = sessions.get(set_name) or []
        if set_name == "real":
            sess = real_primary(sess)
        res, rnd = {}, {}
        for condition in CONDITIONS:
            rows = _sessions_by_condition(sess, condition)
            if not rows:
                res[condition] = _no_data([f"runs/{set_name}/sessions.jsonl"])
                rnd[condition] = _no_data([f"runs/{set_name}/sessions.jsonl"])
                continue
            res[condition] = _resolution_block(rows)
            rnd[condition] = _rounds_block(rows)
        out["resolution_rate_query"]["sets"][set_name] = res
        out["rounds_to_converge"]["sets"][set_name] = rnd
    return out


def _wilcoxon_subset_fields(x, y) -> dict:
    """The same Wilcoxon fields the S_all H1 rows carry (no Holm, no pass flag)."""
    res = wilcoxon_pratt(x, y, alternative="less")
    _, med_lo, med_hi = bootstrap_median_diff(x, y)
    return {
        "statistic": res.statistic, "p": res.p, "n": res.n,
        "n_zero": res.n_zero, "n_nonzero": res.n_nonzero, "all_zero": res.all_zero,
        "p_method": res.p_method, "zstatistic": res.zstatistic,
        "median_paired_diff": median_paired_diff(x, y),
        "median_diff_ci95": [med_lo, med_hi],
        "rank_biserial": rank_biserial(x, y),
    }


def _subset_descriptives(primary: list[dict], qset: set) -> dict:
    """Per-condition ``final_conflicts`` and ``cost_usd`` descriptives on a subset."""
    out = {}
    for condition in CONDITIONS:
        rows = [s for s in primary
                if session_key(s)[1] == condition and session_key(s)[0] in qset]
        if not rows:
            out[condition] = _no_data(["runs/real/sessions.jsonl"])
            continue
        out[condition] = {
            "n_queries": len({session_key(s)[0] for s in rows}),
            "n_sessions": len(rows),
            "final_conflicts": describe(list(per_query(rows, final_conflicts).values())),
            "cost_usd": describe(list(per_query(rows, cost_usd).values())),
        }
    return out


def _subset_h2b(primary: list[dict], qset: set) -> dict:
    """H2b unresolved-reason distribution restricted to a subset (Wilson CIs)."""
    rows = [s for s in primary
            if session_key(s)[1] != "baseline" and session_key(s)[0] in qset]
    reasons: dict[str, int] = defaultdict(int)
    total = 0
    for s in rows:
        for reason, n in (s.get("unresolved_reason_counts") or {}).items():
            if n:
                reasons[reason] += n
                total += n
    return {
        "unresolved_total": total,
        "reasons": {r: {"count": n, "wilson": wilson(n, total)}
                    for r, n in sorted(reasons.items())},
        "n_queries": len(qset), "n_sessions": len(rows),
    }


def _subset_h3a(all_real: list[dict], qset: set) -> dict:
    """H3a replay determinism (run_index 1..3) restricted to a subset."""
    by_query_cond: dict[tuple, list[dict]] = defaultdict(list)
    for s in all_real:
        qid, cond, _ = session_key(s)
        if qid in qset:
            by_query_cond[(qid, cond)].append(s)
    matched = total = 0
    for key, rows in sorted(by_query_cond.items()):
        runs = sorted(rows, key=lambda s: session_key(s)[2])
        if len(runs) < 2:
            continue
        total += 1
        sigs = [_h3a_signature(s) for s in runs]
        if all(sig == sigs[0] for sig in sigs):
            matched += 1
    return {
        "pairs": total, "exact": matched,
        "exact_pct": (matched / total) if total else None,
        "wilson": wilson(matched, total) if total else None,
        "n_queries": len(qset),
    }


def _real_subset_entry(name: str, queries: list[str], primary: list[dict],
                       all_real: list[dict]) -> dict:
    """One declared subset: tests when n ≥ 3, descriptives always (protocol §13)."""
    qset = set(queries)
    entry = {
        "method": f"Descriptive sensitivity subset {name} (declared before replay 1); "
                  "no hypothesis re-decided. n < 3 reports descriptives only.",
        "n": len(queries), "queries": queries,
    }

    def pq(condition, metric):
        return per_query([s for s in primary
                          if session_key(s)[1] == condition and session_key(s)[0] in qset],
                         metric)

    if len(queries) >= 3:
        targeted = pq("targeted", final_conflicts)
        entry["h1_a"] = _wilcoxon_subset_fields(
            *pair_queries(targeted, pq("baseline", final_conflicts))[:2])
        entry["h1_c"] = _wilcoxon_subset_fields(
            *pair_queries(targeted, pq("broadcast", final_conflicts))[:2])
        cost_x, cost_y, cost_q = pair_queries(pq("targeted", cost_usd),
                                              pq("broadcast", cost_usd))
        est, lo, hi = bootstrap_mean_diff(cost_x, cost_y, sided="two")
        entry["h1_c_cost"] = {"estimate": est, "ci95": [lo, hi], "n": len(cost_q)}
        entry["h2b"] = _subset_h2b(primary, qset)
        entry["h3a"] = _subset_h3a(all_real, qset)
    entry["descriptives"] = _subset_descriptives(primary, qset)
    return entry


def row_real_sensitivity(root: Path, sessions: dict[str, list[dict]], allow_missing: bool) -> dict:
    """Declared real-set sensitivity subsets (§13 f88b105), descriptive only.

    Recomputes the real primary-run statistics on S_serpapi_flight, S_full_real and
    S_full_real_geo. The subsets are declared before replay 1 and no hypothesis is
    re-decided on them: no Holm, no pass flag. S_full_real_geo (n = 2) is descriptives only.
    """
    missing = [rel for rel in ("real_inventory_provenance.csv", "real_set_strata.md")
               if not (root / rel).exists()]
    if sessions.get("real") is None:
        missing.append("runs/real/sessions.jsonl")
    if missing:
        return _missing(sorted(set(missing)))
    subsets = load_real_subsets(root)
    real = sessions.get("real") or []
    primary = real_primary(real)
    return {
        "status": "ok",
        "method": "Declared sensitivity subsets, descriptive; no hypothesis re-decided; "
                  "defined before replay 1 (protocol §13, f88b105). Real primary run "
                  "(run_index 1). S_all (25) is the pre-registered analysis and is not "
                  "recomputed here; n < 3 reports descriptives only.",
        "subsets": {name: _real_subset_entry(name, subsets[name], primary, real)
                    for name in REAL_SUBSET_NAMES},
    }


def _read_kalyan_labels(path: Path, types: list[str], *, strict: bool) -> dict[str, set[str]]:
    """Read a Kalyan labeling CSV → {sheet_id: set(types)}.

    ``strict`` mirrors the cleaned ``rq4_labels_kalyan.csv`` (a blank sheet id or a
    blank ``gold_types`` fails loudly). The raw first-pass export may carry a stray
    all-empty row, which ``strict=False`` skips.
    """
    labels: dict[str, set[str]] = {}
    for row in _read_csv_skipping_comments(path):
        sheet_id = (row.get("sheet_id") or "").strip()
        raw = (row.get("gold_types") or "").strip()
        if not sheet_id:
            if strict:
                raise SystemExit(f"{path.name}: a data row has a blank sheet_id")
            continue
        if not raw:
            raise SystemExit(
                f"{path.name}: blank gold_types for sheet {sheet_id!r} "
                "(enter 'none' or ';'-separated types)"
            )
        if raw.lower() == "none":
            labels[sheet_id] = set()
            continue
        lbl: set[str] = set()
        for t in raw.split(";"):
            t = t.strip()
            if not t:
                continue
            if t not in types:
                raise SystemExit(
                    f"{path.name}: unknown type {t!r} for sheet {sheet_id!r}; "
                    f"allowed types are {types}"
                )
            lbl.add(t)
        labels[sheet_id] = lbl
    return labels


def _rq4_agreement(probe_gold: dict[str, set[str]], types: list[str],
                   key: dict[str, str], kalyan: dict[str, set[str]], label: str) -> dict:
    abhishek: list[set[str]] = []
    second: list[set[str]] = []
    disagreements: list[tuple[str, list, list]] = []
    for sheet_id in sorted(key):
        probe_id = key[sheet_id]
        if probe_id not in probe_gold:
            raise SystemExit(
                f"rq4_sheet_key.csv: sheet {sheet_id!r} maps to unknown probe {probe_id!r}"
            )
        if sheet_id not in kalyan:
            raise SystemExit(f"{label}: missing row for sheet {sheet_id!r}")
        a = probe_gold[probe_id]
        k = kalyan[sheet_id]
        abhishek.append(a)
        second.append(k)
        if a != k:
            disagreements.append((probe_id, sorted(a), sorted(k)))

    per_type = {}
    for t in types:
        a_bits = [1 if t in s else 0 for s in abhishek]
        k_bits = [1 if t in s else 0 for s in second]
        per_type[t] = {
            "percent_agreement": percent_agreement(a_bits, k_bits),
            "cohen_kappa": cohen_kappa(a_bits, k_bits),
        }

    exact = sum(1 for a, k in zip(abhishek, second) if a == k)
    return {
        "n_probes": len(abhishek),
        "exact_set_agreement_rate": round(exact / len(abhishek), 6) if abhishek else None,
        "per_type": per_type,
        "disagreements": disagreements,
    }


def row_rq4_gold_agreement(root: Path, allow_missing: bool) -> dict:
    """RQ4 inter-labeler agreement: Kalyan's labels vs Abhishek's merged gold.

    Reports the self-checked labels (``rq4_labels_kalyan.csv``) at the top level and,
    when present, the same statistics for Kalyan's raw first pass
    (``rq4_kalyan/rq4_labels_kalyan_raw_export.csv``, cleaned the same way, without
    the three self-check changes) under ``raw_first_pass``.
    """
    kalyan_path = root / "rq4_labels_kalyan.csv"
    key_path = root / "rq4_sheet_key.csv"
    probes_path = root / "rq4_probes.json"
    raw_path = root / "rq4_kalyan" / "rq4_labels_kalyan_raw_export.csv"

    missing = [p.name for p in (probes_path, key_path, kalyan_path) if not p.exists()]
    if missing:
        return _missing(missing)

    probes = _read_json(probes_path)
    types = list(probes.get("types") or [])
    probe_gold = {p["id"]: set(p.get("gold") or []) for p in probes.get("probes", [])}
    key = {r["sheet_id"]: r["probe_id"] for r in _read_csv_skipping_comments(key_path)}

    final = _rq4_agreement(probe_gold, types, key,
                           _read_kalyan_labels(kalyan_path, types, strict=True), "final")
    result = {
        "status": "ok",
        "method": "Second labeler (Kalyan) vs Abhishek's merged gold in rq4_probes.json: "
                  "per-type presence/absence percent agreement and Cohen's κ, plus the "
                  "exact-set agreement rate; disagreements listed as (probe, Abhishek, Kalyan). "
                  "Top level = self-checked labels; raw_first_pass = the raw export",
        "n_probes": final["n_probes"],
        "exact_set_agreement_rate": final["exact_set_agreement_rate"],
        "per_type": final["per_type"],
        "disagreements": final["disagreements"],
        "sources": ["rq4_labels_kalyan.csv", "rq4_sheet_key.csv", "rq4_probes.json"],
    }
    if raw_path.exists():
        raw = _rq4_agreement(probe_gold, types, key,
                             _read_kalyan_labels(raw_path, types, strict=False),
                             "raw_first_pass")
        result["raw_first_pass"] = raw
        result["sources"].append("rq4_kalyan/rq4_labels_kalyan_raw_export.csv")
    return result


def load_billing(root: Path) -> dict:
    """Billing reconciliation summary for the header (written by reconcile_billing.py)."""
    path = root / "billing_reconciliation.json"
    if not path.exists():
        return {"status": "missing_input"}
    doc = _read_json(path)
    return {
        "pass": doc.get("pass"),
        "delta_pct": doc.get("deltas", {}).get("cost_delta_pct"),
    }


# ── Report assembly and output ────────────────────────────────────────────────

def build_report(root: Path, allow_missing: bool) -> tuple[dict, list[str]]:
    manifest = load_manifest(root)
    sessions = {n: load_sessions(root, n) for n in SETS}
    sessions = {n: apply_drops(v, n, dropped_queries(load_failures(root)))
                for n, v in sessions.items() if v is not None}

    missing = []
    if manifest is None:
        missing.append("query_manifest.csv")
    for n in SETS:
        if n not in sessions:
            missing.append(f"runs/{n}/sessions.jsonl")
    for rel in ("h2c/author/author_scores.csv", "h2c/rater/rater_scores.csv",
                "h2c/KEY_DO_NOT_SHARE.csv", "rq4_probes.json", "rq4/isolation.json",
                "rq4/shipped.json", "model_manifest.json",
                "real_inventory_provenance.csv", "real_set_strata.md"):
        if not (root / rel).exists():
            missing.append(rel)

    if missing and not allow_missing:
        raise SystemExit(
            "missing inputs (use --allow-missing to emit missing_input rows):\n  "
            + "\n  ".join(sorted(set(missing)))
        )

    rows = {
        "H1a_H1c": row_h1(root, sessions, allow_missing),
        "H1b": row_h1b(root, sessions, allow_missing),
        "H1d": row_h1d(root, sessions, allow_missing),
        "H2a": row_h2a(root, sessions, allow_missing),
        "H2b": row_h2b(root, sessions, allow_missing),
        "H2c": row_h2c(root, allow_missing),
        "H3a": row_h3a(root, sessions, allow_missing),
        "H3b": row_h3b(root, sessions, allow_missing),
        "H4": row_h4(root, manifest, sessions, allow_missing),
        "H5": row_h5(root, sessions, allow_missing),
        "rq4_gold_agreement": row_rq4_gold_agreement(root, allow_missing),
        "descriptives": row_descriptives(root, sessions, allow_missing),
        "real_sensitivity": row_real_sensitivity(root, sessions, allow_missing),
        "convergence": row_convergence(root, sessions, allow_missing),
    }

    mm_diffs = load_model_manifest_diffs(root)
    header = {
        "git_head": _git_head(),
        "root": str(root),
        "inputs": {rel: _sha256(root / rel) for rel in sorted(missing) if (root / rel).exists()},
        "model_manifest": {
            "diffs": mm_diffs,
            "unchanged": mm_diffs is not None and len(mm_diffs) == 0,
            "method": "compare_snapshots diff list; empty = unchanged",
        },
        "billing": load_billing(root),
    }
    return {"header": header, "rows": rows}, missing


def _md_table(doc: dict) -> str:
    lines = []
    for hypothesis, row in doc["rows"].items():
        lines.append(f"## {hypothesis}")
        lines.append(f"status: {row.get('status')}")
        if row.get("status") == "missing_input":
            lines.append("missing: " + ", ".join(row.get("missing", [])))
            continue
        for key, value in row.items():
            if key in ("status", "sources"):
                continue
            lines.append(f"- {key}: {json.dumps(value, sort_keys=True, default=str)}")
    return "\n".join(lines)


# ── Paper-ready tables and figure data (from the JSON document only) ──────────

DASH = "—"
_SUPERSCRIPT = str.maketrans("0123456789-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻")


def _fmt_p(p) -> str:
    """Three decimals at or above 0.001; scientific notation to two significant figures below."""
    if p is None:
        return DASH
    if p >= 0.001:
        return f"{p:.3f}"
    mantissa, exponent = f"{p:.1e}".split("e")
    return f"{mantissa} × 10{str(int(exponent)).translate(_SUPERSCRIPT)}"


def _fmt_num(x, dec: int = 2) -> str:
    if x is None:
        return DASH
    if float(x).is_integer():
        return str(int(x))
    return f"{x:.{dec}f}"


def _fmt_cost(x) -> str:
    return DASH if x is None else f"{x:.4f}"


def _fmt_ci(pair, dec: int = 2) -> str:
    if pair is None or pair[0] is None:
        return DASH
    return f"[{_fmt_num(pair[0], dec)}, {_fmt_num(pair[1], dec)}]"


def _fmt_desc(desc: dict, dec: int = 2) -> str:
    if not desc or desc.get("n") in (None, 0):
        return DASH
    median = _fmt_num(desc["median"], dec)
    q1 = _fmt_num(desc["q1"], dec)
    q3 = _fmt_num(desc["q3"], dec)
    mean = _fmt_num(desc["mean"], dec)
    sd = DASH if desc["sd"] is None else _fmt_num(desc["sd"], dec)
    return f"{median} [{q1}, {q3}] ({mean} ({sd}))"


def _fmt_pct(wilson) -> str:
    if wilson is None:
        return DASH
    p, lo, hi = wilson
    return f"{100 * p:.1f}% [{100 * lo:.1f}, {100 * hi:.1f}]"


def _md_rows(header, rows) -> str:
    lines = ["| " + " | ".join(header) + " |",
             "|" + "|".join(["---"] * len(header)) + "|"]
    for r in rows:
        lines.append("| " + " | ".join(str(c) for c in r) + " |")
    return "\n".join(lines)


def _table_a_rows(doc) -> list:
    rows = doc["rows"]
    h1 = rows.get("H1a_H1c", {})
    h1b = rows.get("H1b", {})
    h1d = rows.get("H1d", {})
    h2a = rows.get("H2a", {})
    h2b = rows.get("H2b", {})
    h2c = rows.get("H2c", {})
    h3a = rows.get("H3a", {})
    h3b = rows.get("H3b", {})
    h4 = rows.get("H4", {})
    h5 = rows.get("H5", {})
    billing = doc["header"].get("billing", {})
    out: list = []

    for key, hyp, other in (("h1_a_synthetic", "H1a", "baseline"),
                            ("h1_a_real", "H1a", "baseline"),
                            ("h1_c_synthetic", "H1c", "broadcast"),
                            ("h1_c_real", "H1c", "broadcast")):
        t = h1.get("tests", {}).get(key, {})
        if not t or "status" in t:
            continue
        setname = "synthetic" if key.endswith("synthetic") else "real"
        holm = t.get("holm_p")
        verdict = ("pass (Holm p < 0.05)" if holm is not None and holm < 0.05
                   else "not significant")
        effect = (f"median {_fmt_num(t.get('median_paired_diff'))} "
                  f"{_fmt_ci(t.get('median_diff_ci95'))}; "
                  f"rank-biserial {_fmt_num(t.get('rank_biserial'))}")
        out.append([hyp, setname, f"targeted vs {other} (final_conflicts)",
                    f"{t.get('n')} ({t.get('n_nonzero')})",
                    "Wilcoxon signed-rank (Pratt), one-sided less",
                    _fmt_num(t.get("statistic")), _fmt_p(t.get("p")), _fmt_p(holm),
                    effect, verdict])

    for label in ("final_conflicts", "introductions", "reopened", "invocations",
                  "cost_usd"):
        t = h1b.get("tests", {}).get(label, {})
        if not t or "estimate" not in t:
            continue
        dec = 4 if label == "cost_usd" else 2
        margin = "margin 0.1" if label == "final_conflicts" else "margin 0"
        effect = (f"mean {_fmt_num(t.get('estimate'), dec)} "
                  f"{_fmt_ci(t.get('ci95'), dec)}")
        out.append(["H1b", "synthetic", f"targeted vs full_rerun ({label})",
                    f"{len(t.get('queries', []))}",
                    f"Paired bootstrap, one-sided upper ({margin})",
                    _fmt_num(t.get("estimate"), dec), DASH, DASH, effect,
                    "pass" if t.get("pass") else "fail"])

    c = h1d.get("cost", {})
    if c and "estimate" in c:
        out.append(["H1d", "synthetic", "targeted vs baseline (cost_usd)",
                    f"{len(c.get('queries', []))}", "Paired bootstrap, two-sided",
                    _fmt_cost(c.get("estimate")), DASH, DASH,
                    f"mean {_fmt_cost(c.get('estimate'))} "
                    f"{_fmt_ci([c.get('lo'), c.get('hi')], 4)}",
                    "pass" if c.get("includes_zero_or_below") else "fail (95% CI above 0)"])

    if h2a.get("status") == "ok":
        out.append(["H2a", "synthetic", "resolution_rate_conflict",
                    f"{h2a.get('r1_total')}", "Wilson 95% CI",
                    f"{h2a.get('resolved')}/{h2a.get('r1_total')}", DASH, DASH,
                    _fmt_pct(h2a.get("wilson")), "pass" if h2a.get("pass") else "fail"])

    if h2b.get("status") == "ok":
        n = h2b.get("unresolved_total")
        frac = h2b.get("classifiable_fraction") or 0.0
        out.append(["H2b", "real", "unresolved_reason classifiable",
                    f"{n}", "Wilson 95% CI / classifiable fraction",
                    f"{round(frac * n)}/{n}", DASH, DASH,
                    f"{100 * frac:.1f}%", "pass" if h2b.get("pass") else "fail"])

    if h2c.get("status") == "ok":
        out.append(["H2c", "synthetic (mock inventory)", "fully coherent (assessable plans)",
                    f"{h2c.get('assessable_n')}", "Proportion (Wilson 95% CI)",
                    f"{h2c.get('fully_coherent_k')}/{h2c.get('fully_coherent_n')}",
                    DASH, DASH, _fmt_pct(h2c.get("fully_coherent_wilson")),
                    "pass" if h2c.get("pass") else "fail"])

    if h3a.get("status") == "ok":
        out.append(["H3a", "real", "replay determinism", f"{h3a.get('pairs')}",
                    "Exact match across replays",
                    f"{h3a.get('exact')}/{h3a.get('pairs')}", DASH, DASH,
                    _fmt_pct(h3a.get("wilson")), "pass" if h3a.get("pass") else "fail"])

    if h3b.get("status") == "ok":
        share = h3b.get("variance_share_non_conflict")
        out.append(["H3b", "real", "variance from non-conflict components", DASH,
                    "Per-component CV", _fmt_num(share), DASH, DASH,
                    f"{100 * (share or 0):.1f}%", "pass" if h3b.get("pass") else "fail"])

    controls = h4.get("rules", {}).get("controls", {})
    if controls and "spurious_sessions" in controls:
        out.append(["H4a", "control", "rules spurious on controls",
                    f"{controls.get('n_sessions')}",
                    "Spurious sessions (Wilson 95% CI)",
                    f"{controls.get('spurious_sessions')}/{controls.get('n_sessions')}",
                    DASH, DASH, _fmt_pct(controls.get("spurious_sessions_wilson")),
                    "pass" if controls.get("pass") else "fail"])

    rg = h4.get("recall_gain", {})
    if rg:
        fp = h4.get("fp_rerun_cost_usd") or {}
        iso = rg.get("isolation", {}).get("overall")
        ship = rg.get("shipped", {}).get("overall")
        n_probes = rows.get("rq4_gold_agreement", {}).get("n_probes", DASH)
        out.append(["H4b", "probes", "LLM detector recall gain", f"{n_probes}",
                    "Recall gain (isolation / shipped)",
                    f"{_fmt_num(iso, 3)} / {_fmt_num(ship, 3)}", DASH, DASH,
                    f"fp re-run cost ${_fmt_cost(fp.get('total'))}",
                    "not supported (no §9 pass criterion)"])

    for label in ("reopened", "r3_used"):
        t = h5.get("tests", {}).get(label, {})
        if not t or "status" in t:
            continue
        effect = (f"median {_fmt_num(t.get('median_paired_diff'))} "
                  f"{_fmt_ci(t.get('median_diff_ci95'))}; "
                  f"rank-biserial {_fmt_num(t.get('rank_biserial'))}")
        out.append(["H5", "synthetic", f"two_way vs targeted ({label})",
                    f"{t.get('n')} ({t.get('n_nonzero')})",
                    "Wilcoxon signed-rank (Pratt), one-sided greater",
                    _fmt_num(t.get("statistic")), _fmt_p(t.get("p")), DASH,
                    effect, "exploratory"])

    if billing and billing.get("delta_pct") is not None:
        delta = billing.get("delta_pct")
        out.append(["Billing", "window", "cost reconciliation", DASH,
                    "Billing reconciliation", f"{delta:+.2f}%", DASH, DASH,
                    f"{delta:+.2f}%", "pass" if billing.get("pass") else "fail"])

    return out


def _table_d_rows(doc) -> list:
    """Table D — declared real-set sensitivity subsets (from the JSON only)."""
    rs = doc["rows"].get("real_sensitivity", {})
    if rs.get("status") != "ok":
        return []
    out: list = []
    for name in REAL_SUBSET_NAMES:
        e = rs.get("subsets", {}).get(name)
        if not e:
            continue
        h1a, h1c = e.get("h1_a"), e.get("h1_c")
        if h1a and h1c:
            stat = f"{_fmt_num(h1a.get('statistic'))} / {_fmt_num(h1c.get('statistic'))}"
            nz = f"{h1a.get('n_nonzero')} / {h1c.get('n_nonzero')}"
            p = f"{_fmt_p(h1a.get('p'))} / {_fmt_p(h1c.get('p'))}"
            md = (f"{_fmt_num(h1a.get('median_paired_diff'))} "
                  f"{_fmt_ci(h1a.get('median_diff_ci95'))} / "
                  f"{_fmt_num(h1c.get('median_paired_diff'))} "
                  f"{_fmt_ci(h1c.get('median_diff_ci95'))}")
        else:
            stat = nz = p = md = "descriptives only (n < 3)"
        h3a = e.get("h3a") or {}
        h2b = e.get("h2b") or {}
        out.append([
            name, e.get("n"), stat, nz, p, md,
            f"{h3a.get('exact')}/{h3a.get('pairs')}" if h3a else DASH,
            h2b.get("unresolved_total", DASH) if h2b else DASH,
        ])
    return out


def _table_e_rows(doc) -> list:
    """Table E — resolution per query and rounds to converge (from the JSON only)."""
    conv = doc["rows"].get("convergence", {})
    if conv.get("status") != "ok":
        return []
    rrq = conv.get("resolution_rate_query", {}).get("sets", {})
    rtc = conv.get("rounds_to_converge", {}).get("sets", {})
    out: list = []
    for set_name in ("synthetic", "real", "control"):
        for condition in CONDITIONS:
            r = rrq.get(set_name, {}).get(condition)
            if not isinstance(r, dict) or "per_query" not in r:
                continue
            pq = r["per_query"]
            d = rtc.get(set_name, {}).get(condition) or {}
            out.append([
                set_name, condition, pq.get("n"),
                f"{pq.get('k')}/{pq.get('n')}",
                _fmt_pct(pq.get("wilson")),
                d.get("r1", DASH), d.get("r2", DASH), d.get("r3", DASH),
                d.get("not_converged", DASH),
                d.get("sessions_with_introductions", DASH),
            ])
    return out


def _desc_header() -> list:
    return ["Condition", "n queries", "n sessions", "final_conflicts", "introductions",
            "reopened", "invocations", "hub_calls", "cost_usd", "wall_s", "R3 used"]


def _descriptive_table(doc, set_name: str) -> list:
    desc_row = doc["rows"].get("descriptives", {})
    conditions = desc_row.get("sets", {}).get(set_name, {})
    rows = []
    for condition in CONDITIONS:
        e = conditions.get(condition)
        if not e or "status" in e:
            rows.append([condition] + [DASH] * 10)
            continue
        rows.append([
            condition, e.get("n_queries"), e.get("n_sessions"),
            _fmt_desc(e.get("final_conflicts")),
            _fmt_desc(e.get("introductions")),
            _fmt_desc(e.get("reopened")),
            _fmt_desc(e.get("invocations")),
            _fmt_desc(e.get("hub_calls")),
            _fmt_desc(e.get("cost_usd"), 4),
            _fmt_desc(e.get("wall_s")),
            f"{100 * (e.get('r3_used_share') or 0):.1f}%",
        ])
    return rows


RQ4_PROBE_TYPES = ("location_mismatch", "timing_inefficiency", "weather_activity_mismatch",
                   "checkin_impossible", "budget_violation", "visa_timing",
                   "preference_mismatch")


def _micro_counts(pr: dict) -> tuple[int, int, int]:
    """Sum (tp, fp, fn) across a ``_precision_recall`` per-type dict (micro totals)."""
    return (sum(v["tp"] for v in pr.values()),
            sum(v["fp"] for v in pr.values()),
            sum(v["fn"] for v in pr.values()))


def _micro_pr(pr: dict):
    """Micro-averaged (precision Wilson, recall Wilson) over the per-type counts."""
    tp, fp, fn = _micro_counts(pr)
    prec = wilson(tp, tp + fp) if tp + fp else None
    rec = wilson(tp, tp + fn) if tp + fn else None
    return prec, rec


def _table_f_summary_rows(doc) -> list:
    """Table F (1/3): detector × configuration precision and recall (from the JSON)."""
    h4 = doc["rows"].get("H4", {})
    if h4.get("status") != "ok":
        return []
    rules = h4.get("rules", {})
    llm = h4.get("llm", {})
    n_probes = doc["rows"].get("rq4_gold_agreement", {}).get("n_probes", DASH)
    out: list = []

    syn = rules.get("synthetic")
    if isinstance(syn, dict):
        prec, rec = _micro_pr(syn)
        out.append(["Rules", "synthetic", "25 queries", _fmt_pct(prec), _fmt_pct(rec),
                    "majority vote of R1 rule types across conditions and runs"])

    ctl = rules.get("controls")
    if isinstance(ctl, dict) and "spurious_sessions" in ctl:
        out.append(["Rules", "controls", f"{ctl.get('n_sessions')} sessions", DASH, DASH,
                    f"spurious {ctl.get('spurious_sessions')}/{ctl.get('n_sessions')} "
                    f"sessions {_fmt_pct(ctl.get('spurious_sessions_wilson'))}; "
                    f"{ctl.get('spurious_queries')}/{ctl.get('n_queries')} queries"])

    probes_rules = rules.get("isolation")
    if isinstance(probes_rules, dict):
        prec, rec = _micro_pr(probes_rules)
        out.append(["Rules", "probes", f"{n_probes} probes", _fmt_pct(prec), _fmt_pct(rec),
                    "deterministic detectors (identical under isolation and shipped)"])

    iso = llm.get("isolation")
    if isinstance(iso, dict):
        prec, rec = _micro_pr(iso)
        out.append(["LLM (isolation)", "probes", f"{n_probes} probes",
                    _fmt_pct(prec), _fmt_pct(rec),
                    "standalone detector, temperature 0, run 1"])

    ship = llm.get("shipped")
    if isinstance(ship, dict):
        prec, rec = _micro_pr(ship)
        out.append(["LLM (shipped, union)", "probes", f"{n_probes} probes",
                    _fmt_pct(prec), _fmt_pct(rec),
                    "in-hub detector, union of 3 repetitions"])

    single = llm.get("shipped_single_call")
    if isinstance(single, dict):
        out.append(["LLM (shipped, single call)", "probes", DASH, "unavailable",
                    "unavailable", single.get("reason", "")])
    return out


def _table_f_per_type_rows(doc) -> list:
    """Table F (2/3): per-type precision and recall (from the JSON)."""
    h4 = doc["rows"].get("H4", {})
    if h4.get("status") != "ok":
        return []
    rules = h4.get("rules", {}).get("isolation", {})
    iso = h4.get("llm", {}).get("isolation", {})
    ship = h4.get("llm", {}).get("shipped", {})
    out: list = []
    for t in RQ4_PROBE_TYPES:
        out.append([
            t,
            _fmt_pct((rules.get(t) or {}).get("precision")),
            _fmt_pct((rules.get(t) or {}).get("recall")),
            _fmt_pct((iso.get(t) or {}).get("precision")),
            _fmt_pct((iso.get(t) or {}).get("recall")),
            _fmt_pct((ship.get(t) or {}).get("precision")),
            _fmt_pct((ship.get(t) or {}).get("recall")),
        ])
    return out


def _table_f_metric_rows(doc) -> list:
    """Table F (3/3): aggregate detector metrics (from the JSON)."""
    h4 = doc["rows"].get("H4", {})
    if h4.get("status") != "ok":
        return []
    out: list = []
    if h4.get("self_consistency_wilson") is not None:
        out.append(["Self-consistency (isolation, temperature 0)",
                    f"{h4.get('self_consistency_k')}/{h4.get('self_consistency_n')}",
                    _fmt_pct(h4.get("self_consistency_wilson")),
                    "same candidate type set across two calls"])
    rv = h4.get("llm", {}).get("shipped_rule_validation")
    if isinstance(rv, dict):
        out.append(["Rule-validation rejection rate (shipped)",
                    f"{rv.get('rejected')}/{rv.get('candidates')}",
                    _fmt_pct(rv.get("wilson")),
                    "rejected = the shipped report's `unverified` candidates"])
    rg = h4.get("recall_gain", {})
    if rg:
        out.append(["Recall gain (isolation)",
                    _fmt_num((rg.get("isolation") or {}).get("overall"), 3), DASH,
                    "recall(LLM run 1) − recall(rules)"])
        out.append(["Recall gain (shipped)",
                    _fmt_num((rg.get("shipped") or {}).get("overall"), 3), DASH,
                    "recall(rules ∪ validated) − recall(rules)"])
    fp = h4.get("fp_rerun_cost_usd")
    if isinstance(fp, dict):
        out.append(["False-positive re-run cost (shipped)",
                    f"${_fmt_cost(fp.get('total'))}", DASH,
                    f"no-resolver candidates: {fp.get('no_resolver_count')}"])
    out.append(["Detector cost", _fmt_cost(h4.get("detector_cost_usd")), DASH,
                h4.get("detector_cost_note") or ""])
    return out


def _table_f_parts(doc) -> list:
    """Table F — RQ4 detector results (built from the JSON only; appended after A–E)."""
    summary = _table_f_summary_rows(doc)
    if not summary:
        return []
    return [
        "## Table F — RQ4 detector results",
        "",
        "Precision and recall are micro-averaged over the seven probe types "
        "(`_precision_recall` tp/fp/fn summed), Wilson 95% CI; rules on synthetic use "
        "the manifest gold and controls have gold `none`.",
        "",
        _md_rows(["Detector", "Configuration", "n", "Precision [95% CI]",
                  "Recall [95% CI]", "Notes"], summary),
        "",
        "Per-type precision and recall (Wilson 95% CI; — where the denominator is 0).",
        "",
        _md_rows(["Type", "Rules P", "Rules R", "LLM isolation P", "LLM isolation R",
                  "LLM shipped P", "LLM shipped R"], _table_f_per_type_rows(doc)),
        "",
        "Aggregate detector metrics.",
        "",
        _md_rows(["Metric", "Value", "[95% CI]", "Notes"], _table_f_metric_rows(doc)),
        "",
        "Rules on probes are identical under the isolation and shipped variants "
        "(deterministic detectors). Single-call precision is unavailable because the "
        "shipped report keeps only the union of the `llm_detector_repetitions` "
        "candidates; rejected by rule validation = the shipped report's `unverified` "
        "candidates, n = its `candidates`.",
        "",
    ]


def build_paper_tables(doc) -> str:
    """Render paper_tables.md (Tables A–F) from the JSON document only."""
    a_header = ["Hypothesis", "Set", "Comparison", "n (non-zero)", "Test", "Statistic",
                "p", "Holm p", "Effect size [95% CI]", "Verdict"]
    d_header = ["Subset", "n", "H1a/H1c statistic", "n non-zero", "p",
                "median diff [95% CI]", "H3a", "unresolved count"]
    e_header = ["Set", "Condition", "Conflicted queries n", "Resolved k/n",
                "Resolved % [Wilson CI]", "R1 conflicts cleared by R1", "by R2", "by R3",
                "R1 conflicts not cleared", "Sessions with introductions"]
    parts = [
        "# Paper tables (v1.5)",
        "",
        "Generated from `paper_numbers.json` only; no verdict or previously reported "
        "number is changed. p to three decimals at or above 0.001, otherwise scientific "
        "notation to two significant figures; costs in USD to four decimals; counts as "
        "median [Q1, Q3] (mean (SD)); proportions as % (Wilson 95% CI).",
        "",
        "## Table A — confirmatory and exploratory tests",
        "",
        _md_rows(a_header, _table_a_rows(doc)),
        "",
        "## Table B — per-condition descriptives, synthetic",
        "",
        _md_rows(_desc_header(), _descriptive_table(doc, "synthetic")),
        "",
        "## Table C — per-condition descriptives, live flights with sandbox hotel inventory",
        "",
        _md_rows(_desc_header(), _descriptive_table(doc, "real")),
        "",
        "## Table D — Real-set sensitivity subsets",
        "",
        _md_rows(d_header, _table_d_rows(doc)),
        "",
        "Subsets are descriptive and pre-declared (protocol §13, f88b105; "
        "`results/v1.5/real_set_strata.md`), defined before replay 1; no hypothesis is "
        "re-decided on them. S_full_real_geo (n = 2) reports descriptives only. Cells "
        "show H1a / H1c where tests apply.",
        "",
        "## Table E — Resolution per query and rounds to converge",
        "",
        _md_rows(e_header, _table_e_rows(doc)),
        "",
        "Descriptive only (protocol §7); no test and no pass flag. Resolution is the "
        "per-query version (conflicted query = per-query median R1 conflicts ≥ 1, resolved "
        "= per-query final_conflicts 0; median across runs, real = run_index 1); because it "
        "uses final_conflicts, it does count conflicts introduced after Round 1. The round "
        "counts are sessions by `convergence_summary.converged_round`, defined by "
        "`agents/conflicts.py` as \"the earliest round after which no Round-1 conflict "
        "remains\" — conflicts introduced after Round 1 are **not** counted there, so the "
        "`Sessions with introductions` column (≥ 1 post-Round-1 introduction) is reported "
        "alongside. The per-session resolution rates are in `paper_numbers.json`.",
        "",
    ]
    parts += _table_f_parts(doc)
    return "\n".join(parts)


def build_figure_csv(doc) -> str:
    """Render the plot-ready per-query CSV from the JSON document only."""
    import io

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["set", "query", "condition", "final_conflicts", "introductions",
                     "reopened", "invocations", "cost_usd", "wall_s"])
    desc_row = doc["rows"].get("descriptives", {})
    sets = desc_row.get("sets", {}) if desc_row.get("status") == "ok" else {}
    for set_name in ("synthetic", "real"):
        conditions = sets.get(set_name, {})
        queries: set = set()
        for e in conditions.values():
            if isinstance(e, dict) and "per_query" in e:
                queries.update(e["per_query"])
        for query in sorted(queries):
            for condition in CONDITIONS:
                e = conditions.get(condition)
                if not isinstance(e, dict) or query not in e.get("per_query", {}):
                    continue
                vals = e["per_query"][query]
                writer.writerow([
                    set_name, query, condition, vals.get("final_conflicts"),
                    vals.get("introductions"), vals.get("reopened"),
                    vals.get("invocations"), vals.get("cost_usd"), vals.get("wall_s"),
                ])
    return buf.getvalue()


def build_paired_vs_baseline_csv(doc) -> str:
    """Render the paired-difference-vs-baseline CSV from the JSON document only."""
    import io

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["set", "condition", "metric", "mean_diff", "ci_lo", "ci_hi",
                     "mean_invocations"])
    desc_row = doc["rows"].get("descriptives", {})
    sets = desc_row.get("sets", {}) if desc_row.get("status") == "ok" else {}
    for set_name in ("synthetic", "real"):
        paired = sets.get(set_name, {}).get("paired_vs_baseline", {})
        for condition in CONDITIONS:
            entry = paired.get(condition)
            if not entry:
                continue
            for metric in ("final_conflicts", "cost_usd"):
                m = entry.get(metric)
                if not m:
                    continue
                writer.writerow([set_name, condition, metric, m["mean_diff"], m["ci_lo"],
                                 m["ci_hi"], entry.get("mean_invocations")])
    return buf.getvalue()


def build_final_conflicts_distribution_csv(doc) -> str:
    """Render the final_conflicts distribution CSV from the JSON document only."""
    import io

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["set", "condition", "n0", "n1", "n2", "n3plus", "n_queries"])
    desc_row = doc["rows"].get("descriptives", {})
    sets = desc_row.get("sets", {}) if desc_row.get("status") == "ok" else {}
    for set_name in ("synthetic", "real"):
        conditions = sets.get(set_name, {})
        for condition in CONDITIONS:
            e = conditions.get(condition)
            if not isinstance(e, dict) or "per_query" not in e:
                continue
            values = [e["per_query"][q].get("final_conflicts")
                      for q in sorted(e["per_query"])]
            values = [v for v in values if v is not None]
            writer.writerow([
                set_name, condition,
                sum(1 for v in values if v == 0),
                sum(1 for v in values if v == 1),
                sum(1 for v in values if v == 2),
                sum(1 for v in values if v >= 3),
                len(values),
            ])
    return buf.getvalue()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default="results/v1.5",
                        help="directory of the v1.5 inputs (default results/v1.5)")
    parser.add_argument("--out", default="results/v1.5/paper_numbers",
                        help="output prefix → <out>.json and <out>.md")
    parser.add_argument("--allow-missing", action="store_true",
                        help="emit missing_input rows instead of exiting non-zero")
    args = parser.parse_args(argv)

    doc, _ = build_report(Path(args.root), args.allow_missing)
    out = Path(args.out)
    out.with_suffix(".json").write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
    out.with_suffix(".md").write_text(_md_table(doc) + "\n")
    tables_path = out.parent / "paper_tables.md"
    tables_path.write_text(build_paper_tables(doc) + "\n")
    fig_dir = out.parent / "figure_data"
    fig_dir.mkdir(parents=True, exist_ok=True)
    fig_paths = {
        "per_query_by_condition.csv": build_figure_csv(doc),
        "paired_vs_baseline.csv": build_paired_vs_baseline_csv(doc),
        "final_conflicts_distribution.csv": build_final_conflicts_distribution_csv(doc),
    }
    for name, text in fig_paths.items():
        (fig_dir / name).write_text(text)
    written = ", ".join(str(fig_dir / name) for name in fig_paths)
    print(f"wrote {out}.json, {out}.md, {tables_path} and {written}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
