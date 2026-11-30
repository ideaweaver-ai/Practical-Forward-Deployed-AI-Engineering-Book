"""One report per eval run: aggregates plus every golden's scores and reasons.

Writes <name>_<date>_<time>.md and .csv to eval_results/reports/.
Each row is (golden, {metric name: metric object}, final agent state or None).
"""

from __future__ import annotations

import csv
from datetime import datetime

from evals.metrics import REPORTS_DIR, THRESHOLD

NO_PLAN_WARNING = "no plans to evaluate"


def _result(metric) -> dict:
    error = getattr(metric, "error", None)
    score = getattr(metric, "score", None)
    if error or score is None:
        return {"score": None, "passed": False, "reason": f"ERROR: {error or 'no score'}"}
    return {
        "score": score,
        "passed": score >= THRESHOLD,
        "reason": (metric.reason or "").strip(),
    }


def _cell(r: dict) -> str:
    return "ERROR" if r["score"] is None else f"{r['score']:.2f} {'PASS' if r['passed'] else 'FAIL'}"


def _one_line(text: str) -> str:
    return " ".join(text.split()).replace("|", "/")


def _meta(golden) -> dict:
    return getattr(golden, "additional_metadata", None) or {}


def print_summary(rows) -> None:
    print("\n" + "=" * 80 + "\nALL METRICS\n" + "=" * 80)
    for i, (golden, metrics, _) in enumerate(rows, 1):
        gid = _meta(golden).get("id", "")
        label = f"{gid}: {golden.input}" if gid else golden.input
        print(f"\n[{i}] {label}")
        for metric_name, metric in metrics.items():
            r = _result(metric)
            print(f"  {metric_name:<32} {_cell(r)}")
            print(f"      {_one_line(r['reason'])}")


def _averages(results) -> dict[str, float]:
    averages = {}
    for m in results[0][1]:
        scored = [r[m]["score"] for _, r, _ in results if r[m]["score"] is not None]
        averages[m] = sum(scored) / len(scored) if scored else float("nan")
    return averages


def metric_averages(rows) -> dict[str, float]:
    results = [
        (golden, {m: _result(obj) for m, obj in metrics.items()}, state)
        for golden, metrics, state in rows
    ]
    return _averages(results)


def write_report(rows, name: str, meta: dict) -> str:
    results = [
        (golden, {m: _result(obj) for m, obj in metrics.items()}, state)
        for golden, metrics, state in rows
    ]
    metric_names = list(results[0][1])
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    md = [f"# Agent Eval report — {datetime.now():%d %b %Y, %H:%M}", ""]
    md += [f"- **{k}:** {v}" for k, v in meta.items()]
    md += [f"- **Goldens:** {len(results)}", f"- **Pass threshold:** {THRESHOLD}", ""]

    md += ["## Aggregate", "", "| Metric | Average score | Passed |", "|---|---|---|"]
    averages = _averages(results)
    for m in metric_names:
        passed = sum(r[m]["passed"] for _, r, _ in results)
        md.append(f"| {m} | {averages[m]:.2f} | {passed}/{len(results)} |")

    md += [
        "",
        "### Pass rate by difficulty",
        "",
        "| Difficulty | " + " | ".join(metric_names) + " |",
        "|---|" + "---|" * len(metric_names),
    ]
    for level in ("easy", "medium", "hard", "difficult"):
        group = [r for g, r, _ in results if _meta(g).get("difficulty") == level]
        if group:
            md.append(
                f"| {level} ({len(group)}) | "
                + " | ".join(
                    f"{sum(r[m]['passed'] for r in group)}/{len(group)}" for m in metric_names
                )
                + " |"
            )

    md += [
        "",
        "### Pass rate by category",
        "",
        "| Category | " + " | ".join(metric_names) + " |",
        "|---|" + "---|" * len(metric_names),
    ]
    categories = sorted({_meta(g).get("category", "") for g, _, _ in results if _meta(g).get("category")})
    for cat in categories:
        group = [r for g, r, _ in results if _meta(g).get("category") == cat]
        if group:
            md.append(
                f"| {cat} ({len(group)}) | "
                + " | ".join(
                    f"{sum(r[m]['passed'] for r in group)}/{len(group)}" for m in metric_names
                )
                + " |"
            )

    warnings = [
        (i, m)
        for i, (_, r, _) in enumerate(results, 1)
        for m in metric_names
        if NO_PLAN_WARNING in r[m]["reason"].lower()
    ]
    if warnings:
        md += ["", "## Warnings", ""]
        md += [
            f"- Golden {i}, {m}: the judge found no plan in the trace, so this score checked nothing."
            for i, m in warnings
        ]

    md += [
        "",
        "## Results per golden",
        "",
        "| # | Id | Difficulty | Category | Task | " + " | ".join(metric_names) + " |",
        "|---|---|---|---|---|" + "---|" * len(metric_names),
    ]
    for i, (g, r, _) in enumerate(results, 1):
        meta_g = _meta(g)
        md.append(
            f"| {i} | {meta_g.get('id', '')} | {meta_g.get('difficulty', '')} | "
            f"{meta_g.get('category', '')} | {_one_line(g.input)} | "
            + " | ".join(_cell(r[m]) for m in metric_names)
            + " |"
        )

    md += ["", "## Details", ""]
    for i, (g, r, state) in enumerate(results, 1):
        meta_g = _meta(g)
        md += [
            f"### {i}. {meta_g.get('id', i)} — {g.input}",
            "",
            f"*Difficulty: {meta_g.get('difficulty', '')} · Category: {meta_g.get('category', '')}*",
            "",
        ]
        if meta_g.get("success_criteria"):
            md += [f"*Success criteria: {meta_g['success_criteria']}*", ""]
        if state:
            md += ["**Plan:**", ""] + [
                f"{n}. {s}" for n, s in enumerate(state.get("plan") or [], 1)
            ]
            md += ["", f"**Agent response:** {_one_line(state.get('response') or '')}", ""]
        for m in metric_names:
            md += [f"**{m}: {_cell(r[m])}**", "", f"- Reason: {_one_line(r[m]['reason'])}", ""]

    md_path = REPORTS_DIR / f"{name}_{stamp}.md"
    md_path.write_text("\n".join(md))

    header = (
        ["#", "id", "difficulty", "category", "task"]
        + [f"{m} {col}" for m in metric_names for col in ("score", "passed", "reason")]
    )
    with open(md_path.with_suffix(".csv"), "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        for i, (g, r, _) in enumerate(results, 1):
            meta_g = _meta(g)
            row = [
                i,
                meta_g.get("id", ""),
                meta_g.get("difficulty", ""),
                meta_g.get("category", ""),
                g.input,
            ]
            for m in metric_names:
                row += [r[m]["score"], r[m]["passed"], _one_line(r[m]["reason"])]
            writer.writerow(row)
    return str(md_path)
