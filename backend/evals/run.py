"""Runs the official sample intents end to end, and writes a report.

    .venv/bin/python -m evals.run                    # The real model from .env
    .venv/bin/python -m evals.run --mock             # Offline, to test the evaluation
    .venv/bin/python -m evals.run --resume NAME      # Continue a run that was stopped
    .venv/bin/python -m evals.run --regrade NAME     # Judge saved answers again, for free

See evals/README.md.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.llm.client import LlmClient
from evals import grading, report, supplemental
from evals.conversation import play
from evals.dataset import CHECKSUMS, Dataset, DatasetError, load_dataset
from evals.grading import FINISHED, INCOMPLETE, RATE_LIMITED
from evals.mock_model import RuleModel
from evals.server import MeteredClient, RunningServer, quiet_logs, running_server

BACKEND = Path(__file__).resolve().parents[1]
RESULTS = Path(__file__).resolve().parent / "results"
# A message usually needs this many model calls. They must fit into the minute it starts in.
CALLS_PER_MESSAGE = 5
LONGEST_WAIT = 120  # Seconds. A longer rate limit is probably the daily one.
ATTEMPTS_IN_A_RUN = 3
Grade = Callable[[dict[str, Any], dict[str, Any], Dataset], dict[str, Any]]
UNFINISHED_IN_A_ROW = 3  # Then something is broken, and more requests would be wasted.


class UsageError(Exception):
    """The command cannot do what was asked."""


class OutOfQuotaError(Exception):
    """The provider refuses more requests for now, or the limit of this run is reached."""


# The judge and the reports of each suite.
SUITES = {"official": (grading.grade, report), "supplemental": (supplemental.grade, supplemental)}


class Pace:
    """Waits before a message until its model calls fit into the limit of the provider."""

    def __init__(self, meter: MeteredClient, per_minute: int, most: int) -> None:
        self._meter = meter
        self._per_minute = per_minute
        self._most = most

    def check_limit(self) -> None:
        """Only between cases, because half a case would be a waste of the calls it has used."""
        if self._most and len(self._meter.started_at) >= self._most:
            raise OutOfQuotaError(f"This run may use only {self._most} model calls")

    def __call__(self) -> None:
        while self._per_minute:
            recent = [at for at in self._meter.started_at if at > time.monotonic() - 60]
            if len(recent) + CALLS_PER_MESSAGE <= max(self._per_minute, CALLS_PER_MESSAGE):
                return
            time.sleep(1)


def parse_ids(text: str) -> set[int]:
    """Read "1,5-8"."""
    ids: set[int] = set()
    for part in text.split(","):
        first, _, last = part.partition("-")
        try:
            ids |= set(range(int(first), int(last or first) + 1))
        except ValueError:
            raise UsageError(f"Not a list of intents: {text}") from None
    return ids


def describe_configuration(settings: Settings, is_mock: bool) -> dict[str, Any]:
    """What must stay the same for the cases of one run to belong together. No secrets."""
    return {
        "model": "mock/rules"
        if is_mock
        else ", ".join(f"{name}/{settings.llm_model(name)}" for name in settings.llm_providers),
        "app_sha256": _hash(sorted((BACKEND / "app").rglob("*.py"))),
        "conversation_sha256": _hash([Path(__file__).with_name("conversation.py")]),
        "dataset_sha256": CHECKSUMS,
        "max_model_calls_per_message": settings.agent_max_model_calls,
        "seconds_per_message": settings.agent_turn_seconds,
        "max_output_tokens": settings.llm_max_output_tokens,
    }


def _hash(paths: Sequence[Path]) -> str:
    digest = hashlib.sha256()
    for path in paths:
        digest.update(str(path.relative_to(BACKEND)).encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def _commit() -> str:
    try:
        command = ["git", "rev-parse", "HEAD"]
        return subprocess.run(
            command, cwd=BACKEND, capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _write(path: Path, data: Any) -> None:
    """Replace the file at once, so that stopping the run never leaves half a file."""
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    os.replace(temporary, path)


def read_cases(directory: Path) -> dict[int, dict[str, Any]]:
    cases = [json.loads(path.read_text()) for path in sorted(directory.glob("cases/*.json"))]
    return {case["intent"]["id"]: case for case in cases}


def open_run(directory: Path, configuration: dict[str, Any], mode: str, resume: bool) -> None:
    path = directory / "manifest.json"
    if resume:
        if not path.exists():
            raise UsageError(f"There is no run at {directory}")
        manifest = json.loads(path.read_text())
        if manifest["configuration"] != configuration:
            changed = [
                key
                for key, value in configuration.items()
                if manifest["configuration"].get(key) != value
            ]
            raise UsageError(
                f"This run used another configuration ({', '.join(changed)}). Its results"
                " cannot be mixed with new ones, so start a new run"
            )
        return
    if path.exists():
        raise UsageError(f"{directory.name} already exists. Use --resume to continue it")
    (directory / "cases").mkdir(parents=True)
    _write(
        path,
        {
            "mode": mode,
            "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "commit": _commit(),
            "configuration": configuration,
        },
    )


def run_case(
    server: RunningServer,
    dataset: Dataset,
    intent: dict[str, Any],
    pace: Pace,
    path: Path,
    grade: Grade = grading.grade,
) -> dict[str, Any]:
    """Run one intent with a new user, and save it. Earlier attempts stay in the file."""
    case = json.loads(path.read_text()) if path.exists() else {"intent": intent, "attempts": []}
    cart = {"items": [], "total": "0"}
    empty = {"turns": [], "interrupted_by": None, "orders": [], "cart": cart}
    attempt = {
        "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "evidence": empty,
        "grade": {"status": INCOMPLETE, "checks": [], "violations": []},
    }
    pace.check_limit()  # Before the file is written, because nothing has started yet.
    case["attempts"].append(attempt)
    case["status"] = INCOMPLETE
    _write(path, case)  # If the run is killed now, the attempt is not forgotten.
    server.meter.take()
    attempt["evidence"] = play(server, dataset, intent, pace)
    attempt["grade"] = grade(intent, attempt["evidence"], dataset)
    case["status"] = attempt["grade"]["status"]
    _write(path, case)
    return case


def run_cases(
    server: RunningServer,
    dataset: Dataset,
    directory: Path,
    ids: set[int],
    pace: Pace,
    grade: Grade = grading.grade,
) -> str | None:
    """Run what is not finished yet. Return why it stopped early, or None."""
    unfinished_in_a_row = 0
    for intent in dataset.intents:
        path = directory / "cases" / f"{intent['id']:02}.json"
        saved = json.loads(path.read_text())["status"] if path.exists() else None
        if intent["id"] not in ids or saved in FINISHED:
            continue
        for number in range(1, ATTEMPTS_IN_A_RUN + 1):
            try:
                case = run_case(server, dataset, intent, pace, path, grade)
            except OutOfQuotaError as error:
                return str(error)
            _print_case(case)
            # Only what the provider refused is tried again. A wrong answer never is.
            turns = case["attempts"][-1]["evidence"]["turns"]
            is_refused = bool(turns) and turns[-1]["status"] == "model_unavailable"
            if case["status"] in FINISHED or not is_refused:
                break
            wait = turns[-1]["retry_after"] or 60
            is_limit = case["status"] == RATE_LIMITED
            if is_limit and (wait > LONGEST_WAIT or number == ATTEMPTS_IN_A_RUN):
                return "The provider's rate limit is reached. Continue later with --resume"
            wait = min(wait, LONGEST_WAIT)
            print(f"     the model is not available, waiting {wait + 1} seconds", flush=True)
            time.sleep(wait + 1)
        unfinished_in_a_row = 0 if case["status"] in FINISHED else unfinished_in_a_row + 1
        if unfinished_in_a_row == UNFINISHED_IN_A_ROW:
            return f"{UNFINISHED_IN_A_ROW} cases in a row could not be finished"
    return None


def _print_case(case: dict[str, Any]) -> None:
    attempt = case["attempts"][-1]
    turns = attempt["evidence"]["turns"]
    calls = sum(len(turn["model_calls"]) for turn in turns)
    seconds = sum(turn["latency_ms"] for turn in turns) / 1000
    print(
        f"{case['intent']['id']:>3}  {case['status']:<12} {calls:>2} model calls,"
        f" {seconds:5.1f} s, {len(attempt['evidence']['orders'])} orders"
        f"  {case['intent']['text']}",
        flush=True,
    )
    for check in attempt["grade"]["checks"]:
        if not check["passed"] and case["status"] in FINISHED:
            print(f"     {check['name']}: {check['detail']}", flush=True)


def regrade(directory: Path, dataset: Dataset, grade: Grade = grading.grade) -> None:
    for id, case in read_cases(directory).items():
        for attempt in case["attempts"]:
            if attempt["evidence"]["turns"]:
                attempt["grade"] = grade(case["intent"], attempt["evidence"], dataset)
        case["status"] = case["attempts"][-1]["grade"]["status"]
        _write(directory / "cases" / f"{id:02}.json", case)


def main(argv: Sequence[str] | None = None, results: Path = RESULTS) -> int:
    parser = argparse.ArgumentParser(description="Evaluate Genie with the official intents.")
    parser.add_argument("--mock", action="store_true", help="use fixed rules, not a real model")
    parser.add_argument("--name", help="the name of a new run. The default is the current time")
    parser.add_argument("--resume", metavar="NAME", help="continue a run")
    parser.add_argument("--regrade", metavar="NAME", help="judge a run again, without a model")
    parser.add_argument("--ids", help='which intents, such as "1,5-8". The default is all')
    parser.add_argument(
        "--suite",
        choices=SUITES,
        default="official",
        help="supplemental: our own requests about delivery time, spice level and quantity",
    )
    parser.add_argument(
        "--rpm", type=int, default=10, help="model calls per minute, 0 for no limit"
    )
    parser.add_argument(
        "--max-model-calls", type=int, default=300, help="start no new case after so many"
    )
    options = parser.parse_args(argv)
    quiet_logs()
    mode = "mock" if options.mock else "real"
    name = options.regrade or options.resume or options.name
    if options.suite != "official":
        results = results / options.suite  # Never beside the official results.
    grade, reports = SUITES[options.suite]
    directory = results / mode / (name or datetime.now(UTC).strftime("%Y-%m-%dT%H%M%SZ"))
    try:
        dataset = load_dataset()
        if options.suite == "supplemental":
            dataset = replace(dataset, intents=supplemental.load_intents())
        known = {intent["id"] for intent in dataset.intents}
        ids = parse_ids(options.ids) if options.ids else known
        if unknown := ids - known:
            raise UsageError(f"There are no intents {sorted(unknown)}")
        if options.regrade:
            if not (directory / "manifest.json").exists():
                raise UsageError(f"There is no run at {directory}")
            regrade(directory, dataset, grade)
            stopped = None
        else:
            stopped = _run(options, directory, dataset, ids, mode)
    except (UsageError, DatasetError) as error:
        print(error, file=sys.stderr)
        return 2
    cases = read_cases(directory)
    reports.write_reports(directory, cases, dataset)
    finished = sum(case["status"] in FINISHED for case in cases.values())
    passed = sum(case["status"] == "passed" for case in cases.values())
    print(f"\n{passed} passed of {finished} finished. Report: {directory / 'summary.md'}")
    if stopped:
        print(f"Stopped early: {stopped}\nContinue with: --resume {directory.name}")
        return 3
    return 0


def _run(
    options: argparse.Namespace, directory: Path, dataset: Dataset, ids: set[int], mode: str
) -> str | None:
    settings = Settings()
    if options.mock:
        settings = settings.model_copy(update={"llm_providers": ["mock"]})
    elif "mock" in settings.llm_providers:
        raise UsageError("LLM_PROVIDERS in .env has mock. Choose a real provider, or use --mock")
    configuration = describe_configuration(settings, options.mock)
    if options.suite == "supplemental":
        configuration["supplemental_sha256"] = _hash([supplemental.INTENTS])
    open_run(directory, configuration, mode, resume=bool(options.resume))
    print(f"{directory.name}: {configuration['model']}", flush=True)
    rules = (lambda: LlmClient([RuleModel()], 10, 0)) if options.mock else None
    with running_server(settings, rules) as server:
        per_minute = 0 if options.mock else options.rpm
        pace = Pace(server.meter, per_minute, options.max_model_calls)
        try:
            return run_cases(
                server, dataset, directory, ids, pace, SUITES[options.suite][0]
            )
        except KeyboardInterrupt:
            return "You stopped it"


if __name__ == "__main__":
    sys.exit(main())
