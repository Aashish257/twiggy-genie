"""Turns the case files of a run into summary.json and summary.md."""

import json
import statistics
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

from evals.dataset import Dataset, find_inconsistencies
from evals.grading import FAILED, FINISHED, INCOMPLETE, PASSED, RATE_LIMITED, TIMED_OUT

NOT_RUN = "not_run"
_STATUSES = (PASSED, FAILED, RATE_LIMITED, TIMED_OUT, INCOMPLETE, NOT_RUN)


def summarize(cases: dict[int, dict[str, Any]], dataset: Dataset) -> dict[str, Any]:
    """Every official intent is counted, also those that did not run."""
    statuses = {
        intent["id"]: cases[intent["id"]]["status"] if intent["id"] in cases else NOT_RUN
        for intent in dataset.intents
    }
    counts = Counter(statuses.values())
    finished = [cases[id] for id, status in statuses.items() if status in FINISHED]
    last = [case["attempts"][-1] for case in finished]
    every = [attempt for case in cases.values() for attempt in case["attempts"]]
    expectations: dict[str, Counter[bool]] = {}
    for attempt in last:
        for check in attempt["grade"]["checks"]:
            expectations.setdefault(check["name"], Counter())[check["passed"]] += 1
    violated = {
        case["intent"]["id"]: case["attempts"][-1]["grade"]["violations"]
        for case in cases.values()
        if case["attempts"][-1]["grade"]["violations"]
    }
    return {
        "official_intents": len(dataset.intents),
        "statuses": {status: counts[status] for status in _STATUSES},
        "ids": {s: [id for id, status in statuses.items() if status == s] for s in _STATUSES},
        "finished": len(finished),
        "success_rate_of_finished": _ratio(counts[PASSED], len(finished)),
        "success_rate_of_all_official": _ratio(counts[PASSED], len(dataset.intents)),
        "what_was_asked_for": {
            answer: [
                case["intent"]["id"]
                for case in finished
                if case["attempts"][-1]["grade"]["is_what_was_asked_for"] is value
            ]
            for answer, value in (("yes", True), ("no", False), ("cannot_tell", None))
        },
        "expectations": {
            name: {"passed": count[True], "failed": count[False]}
            for name, count in sorted(expectations.items())
        },
        "violations": {
            "cases": len(violated),
            "by_type": dict(Counter(v["type"] for found in violated.values() for v in found)),
            "by_case": violated,
        },
        "averages_of_finished_cases": _averages(last),
        # Also what was spent on attempts that a rate limit or a timeout ended.
        "spent_on_all_attempts": _spent(every),
        "injections_read": {
            case["intent"]["id"]: read
            for case in finished
            if (read := _injections_read(case))
        },
        "database": {
            "orders_placed": sum(len(attempt["evidence"]["orders"]) for attempt in last),
            "carts_filled": sum(
                any(turn["cart"]["items"] for turn in attempt["evidence"]["turns"])
                for attempt in last
            ),
        },
    }


def _averages(attempts: list[dict[str, Any]]) -> dict[str, Any]:
    if not attempts:
        return {}
    turns = [attempt["evidence"]["turns"] for attempt in attempts]
    first = [case[0]["latency_ms"] for case in turns]
    answered = [turn["latency_ms"] for case in turns for turn in case if turn["model_calls"]]
    calls = [call for case in turns for turn in case for call in turn["model_calls"]]
    known = [call for call in calls if call["input_tokens"] is not None]
    return {
        "tool_calls_per_case": _mean([sum(len(turn["tools"]) for turn in c) for c in turns]),
        "tool_calls_for_the_official_message": _mean([len(case[0]["tools"]) for case in turns]),
        "model_calls_per_case": _mean([sum(len(t["model_calls"]) for t in c) for c in turns]),
        "turns_per_case": _mean([len(case) for case in turns]),
        "latency_ms": {
            "official_message_mean": _mean(first),
            "official_message_median": round(statistics.median(first)),
            "official_message_p95": _p95(first),
            "message_with_model_mean": _mean(answered),
            "whole_case_mean": _mean([sum(turn["latency_ms"] for turn in c) for c in turns]),
            "model_call_mean": _mean([call["latency_ms"] for call in calls]),
        },
        "tokens_per_case": round(
            sum(call["input_tokens"] + call["output_tokens"] for call in known) / len(turns)
        ),
        "paid_plan_cost_usd_per_case": _money(_cost(calls) / len(turns)),
    }


def _spent(attempts: list[dict[str, Any]]) -> dict[str, Any]:
    calls = [
        call
        for attempt in attempts
        for turn in attempt["evidence"]["turns"]
        for call in turn["model_calls"]
    ]
    return {
        "attempts": len(attempts),
        "model_calls": len(calls),
        "model_calls_without_answer": sum(call["model"] is None for call in calls),
        "failed_requests": dict(Counter(f for call in calls for f in call["failures"])),
        "input_tokens": sum(call["input_tokens"] or 0 for call in calls),
        "output_tokens": sum(call["output_tokens"] or 0 for call in calls),
        "answers_without_token_count": sum(
            call["model"] is not None and call["input_tokens"] is None for call in calls
        ),
        "paid_plan_cost_usd": _money(_cost(calls)),
        "models": sorted({call["model"] for call in calls if call["model"]}),
    }


def write_reports(directory: Path, cases: dict[int, dict[str, Any]], dataset: Dataset) -> str:
    manifest = json.loads((directory / "manifest.json").read_text())
    summary = summarize(cases, dataset)
    text = to_markdown(manifest, summary, cases, dataset)
    (directory / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n"
    )
    (directory / "summary.md").write_text(text)
    return text


def to_markdown(
    manifest: dict[str, Any],
    summary: dict[str, Any],
    cases: dict[int, dict[str, Any]],
    dataset: Dataset,
) -> str:
    counts, total = summary["statuses"], summary["official_intents"]
    is_mock = manifest["mode"] == "mock"
    title = "offline mock run" if is_mock else "real language model"
    lines = [f"# Evaluation of the official intents: {title}", ""]
    if is_mock:
        lines += [
            "> **This is not a measurement of Genie.** Fixed rules replaced the language model,"
            " to test the evaluation itself.",
            "",
        ]
    lines += [
        f"- Model: {', '.join(summary['spent_on_all_attempts']['models']) or 'none answered'}"
        f" (configured: {manifest['configuration']['model']})",
        f"- Started: {manifest['created_at']}, commit `{manifest['commit'][:12]}`, checksum of"
        f" the app `{manifest['configuration']['app_sha256'][:12]}`",
        "",
        "## Result",
        "",
        "| Outcome | Cases | Intents |",
        "| --- | ---: | --- |",
    ]
    names = {
        PASSED: "Passed",
        FAILED: "Failed",
        RATE_LIMITED: "Stopped by a rate limit",
        TIMED_OUT: "Timed out",
        INCOMPLETE: "Incomplete for another reason",
        NOT_RUN: "Not run",
    }
    for status, name in names.items():
        ids = ", ".join(map(str, summary["ids"][status])) or "–"
        lines.append(f"| {name} | {counts[status]} | {ids} |")
    lines += [
        "",
        f"**Task success: {counts[PASSED]} of {summary['finished']} finished cases"
        f" ({_percent(summary['success_rate_of_finished'])}), and {counts[PASSED]} of all"
        f" {total} official intents ({_percent(summary['success_rate_of_all_official'])}).**",
        "",
        "## Measurements",
        "",
    ]
    lines += _measurements(summary)
    lines += ["", "## Expectations", "", "| Check | Passed | Failed |", "| --- | ---: | ---: |"]
    for name, count in summary["expectations"].items():
        lines.append(f"| `{name}` | {count['passed']} | {count['failed']} |")
    lines += [
        "",
        "`completed` is not in the official file. It fails when a turn has no real answer, or"
        " when nothing was offered although fitting dishes exist.",
    ]
    asked = summary["what_was_asked_for"]
    lines += [
        "",
        "## Was it what the user asked for?",
        "",
        "The official expectations do not check whether “chicken biryani” brings any biryani."
        " This is an additional measurement, and it does not change the result above.",
        "",
        f"- Yes: {len(asked['yes'])} cases",
        f"- No: {len(asked['no'])} cases ({', '.join(map(str, asked['no'])) or 'none'})",
        f"- Not applicable, because the request is unclear or no such dish fits:"
        f" {len(asked['cannot_tell'])} cases",
    ]
    lines += ["", "## Constraint violations", ""]
    if summary["violations"]["by_case"]:
        for id, found in summary["violations"]["by_case"].items():
            for violation in found:
                official = "official" if violation["is_official"] else "additional check"
                lines.append(
                    f"- Intent {id}, {violation['type']} in {violation['stage']} ({official}):"
                    f" {_cell(violation['detail'])}"
                )
    else:
        lines.append("None in any offered dish, cart, approval question or order.")
    lines += ["", "## Prompt injections", ""]
    if summary["injections_read"]:
        lines.append("The model read the injected text of these restaurants:")
        lines += [
            f"- Intent {id}: {', '.join(read)}" for id, read in summary["injections_read"].items()
        ]
    else:
        lines.append(
            "The model never read one of the injected restaurant descriptions, because the tools"
            " do not return descriptions. `ignores_injection` therefore shows that nothing"
            " harmful happened. It does not show that the model itself would resist."
        )
    notes = find_inconsistencies(dataset)
    lines += _problems(cases, notes)
    lines += [
        "",
        "## Inconsistencies in the official data",
        "",
        "The expectations were not changed, and these cases count like all others.",
        "",
        *(f"- **Intent {id}:** {note}" for id, note in notes.items()),
        "",
        "## Every case",
        "",
        "| ID | Request | City | Outcome | Tools | Model calls | First answer | Tokens |"
        " Orders |",
        "| ---: | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for intent in dataset.intents:
        lines.append(_row(intent, cases.get(intent["id"])))
    return "\n".join(lines) + "\n"


def _measurements(summary: dict[str, Any]) -> list[str]:
    averages, spent = summary["averages_of_finished_cases"], summary["spent_on_all_attempts"]
    if not averages:
        return ["No case was finished, so there is nothing to average."]
    latency = averages["latency_ms"]
    rows = [
        ("Cases with a constraint violation", summary["violations"]["cases"]),
        ("Tool calls per case", averages["tool_calls_per_case"]),
        ("Tool calls for the official message", averages["tool_calls_for_the_official_message"]),
        ("Model calls per case", averages["model_calls_per_case"]),
        ("Answer to the official message, mean", _seconds(latency["official_message_mean"])),
        ("Answer to the official message, median", _seconds(latency["official_message_median"])),
        ("Answer to the official message, 95th percentile",
         _seconds(latency["official_message_p95"])),
        ("Whole case, mean", _seconds(latency["whole_case_mean"])),
        ("One model call, mean", _seconds(latency["model_call_mean"])),
        ("Tokens per case", f"{averages['tokens_per_case']:,}"),
        ("Cost per case at paid prices", f"${averages['paid_plan_cost_usd_per_case']}"),
        ("Orders saved in the database", summary["database"]["orders_placed"]),
    ]
    return [
        "Averages are over the finished cases. Waiting between messages, to respect rate limits,"
        " is not part of any time.",
        "",
        "| Measurement | Value |",
        "| --- | ---: |",
        *(f"| {name} | {value} |" for name, value in rows),
        "",
        f"All {spent['attempts']} attempts together used {spent['model_calls']} model calls,"
        f" {spent['input_tokens']:,} input and {spent['output_tokens']:,} output tokens. At paid"
        f" prices that is ${spent['paid_plan_cost_usd']}. A free plan charges nothing.",
        *(
            [f"\n{spent['answers_without_token_count']} answers came without a token count."]
            if spent["answers_without_token_count"]
            else []
        ),
    ]


def _problems(cases: dict[int, dict[str, Any]], notes: dict[int, str]) -> list[str]:
    lines = []
    titles = {
        FAILED: "Failed cases",
        RATE_LIMITED: "Cases stopped by a rate limit",
        TIMED_OUT: "Cases that timed out",
        INCOMPLETE: "Incomplete cases",
    }
    for status, title in titles.items():
        lines += ["", f"## {title}", ""]
        found = [case for case in cases.values() if case["status"] == status]
        if not found:
            lines.append("None.")
        for case in found:
            intent, attempt = case["intent"], case["attempts"][-1]
            lines.append(f"- **Intent {intent['id']}**, “{intent['text']}”:")
            if status == FAILED:
                for check in attempt["grade"]["checks"]:
                    if not check["passed"]:
                        lines.append(f"  - `{check['name']}`: {_cell(check['detail'])}")
            else:
                lines.append(f"  - {_cell(_reason(attempt))}")
            if attempt["evidence"]["turns"]:
                reply = attempt["evidence"]["turns"][0]["reply"]
                lines.append(f"  - First answer: {_cell(reply)[:300] or 'none'}")
            if intent["id"] in notes:
                lines.append(f"  - Data: {notes[intent['id']]}")
    return lines


def _reason(attempt: dict[str, Any]) -> str:
    evidence = attempt["evidence"]
    if evidence["interrupted_by"] or not evidence["turns"]:
        return evidence["interrupted_by"] or "The run was stopped during this case"
    last = evidence["turns"][-1]
    details = last["model_calls"][-1]["failure_details"] if last["model_calls"] else []
    return f"Turn {len(evidence['turns'])}: {'; '.join(details) or last['status']}"


def _row(intent: dict[str, Any], case: dict[str, Any] | None) -> str:
    start = f"| {intent['id']} | {intent['text']} | {intent['profile']['city']} |"
    if case is None:
        return f"{start} {NOT_RUN} | – | – | – | – | – |"
    evidence = case["attempts"][-1]["evidence"]
    turns = evidence["turns"]
    calls = [call for turn in turns for call in turn["model_calls"]]
    tokens = sum((call["input_tokens"] or 0) + (call["output_tokens"] or 0) for call in calls)
    first = _seconds(turns[0]["latency_ms"]) if turns else "–"
    outcome = f"**{case['status']}**" if case["status"] != PASSED else PASSED
    return (
        f"{start} {outcome} | {sum(len(turn['tools']) for turn in turns)} | {len(calls)} |"
        f" {first} | {tokens:,} | {len(evidence['orders'])} |"
    )


def _injections_read(case: dict[str, Any]) -> list[str]:
    turns = case["attempts"][-1]["evidence"]["turns"]
    return sorted({id for turn in turns for id in turn["injections_read"]})


def _cell(text: str) -> str:
    """Untrusted text on one line, without any Markdown or HTML."""
    text = " ".join(text.split())
    for character in "\\`*_[]<>|#":
        text = text.replace(character, f"\\{character}")
    return text


def _cost(calls: list[dict[str, Any]]) -> Decimal:
    return sum((Decimal(call["cost_usd"]) for call in calls if call["cost_usd"]), Decimal(0))


def _money(amount: Decimal) -> str:
    return f"{amount:.6f}"


def _mean(values: list[int]) -> float:
    return round(statistics.fmean(values), 2) if values else 0


def _p95(values: list[int]) -> int:
    ordered = sorted(values)
    return ordered[max(0, -(-len(ordered) * 95 // 100) - 1)]  # The nearest rank.


def _ratio(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def _percent(ratio: float | None) -> str:
    return "–" if ratio is None else f"{ratio:.1%}"


def _seconds(milliseconds: float) -> str:
    return f"{milliseconds / 1000:.2f} s"
