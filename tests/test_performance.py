from __future__ import annotations

import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from agent_memory_sidecar.rules import plan_rule
from agent_memory_sidecar.setup import install_skill

PLAN_BUDGET_MS = 10.0
SKILL_CLI_BUDGET_MS = 150.0


class PerformanceTests(unittest.TestCase):
    @unittest.skipUnless(
        os.environ.get("AGENT_MEMORY_PERFORMANCE_MODE") in {"gate", "observe"},
        "performance requires an explicit gate or observation mode",
    )
    def test_rule_plan_and_self_contained_cli_p95(self) -> None:
        mode = os.environ["AGENT_MEMORY_PERFORMANCE_MODE"]
        plan_p95: list[float] = []
        cli_p95: list[float] = []
        for _ in range(3):
            p_ms, c_ms = _measure_p95()
            plan_p95.append(p_ms)
            cli_p95.append(c_ms)
        plan_result = _median(plan_p95)
        cli_result = _median(cli_p95)
        print(json.dumps({
            "contract_version": "agent_memory_performance_measurement_v2",
            "mode": mode,
            "per_turn_hook_overhead_ms": 0.0,
            "rule_plan_p95_ms": plan_p95,
            "skill_cli_p95_ms": cli_p95,
            "decision_rule_plan_p95_ms": plan_result,
            "decision_skill_cli_p95_ms": cli_result,
        }, separators=(",", ":")))
        _enforce_local_budget(mode=mode, plan_result=plan_result, cli_result=cli_result)

    def test_hosted_observation_does_not_claim_local_qualification(self) -> None:
        _enforce_local_budget(mode="observe", plan_result=50.0, cli_result=250.0)
        with self.assertRaises(AssertionError):
            _enforce_local_budget(mode="gate", plan_result=50.0, cli_result=250.0)


def _measure_p95() -> tuple[float, float]:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        project = root / "project"
        project.mkdir()
        (project / "AGENTS.md").write_text("# Project\n", encoding="utf-8")
        plan_ms: list[float] = []
        for _ in range(30):
            started = time.perf_counter()
            plan_rule(
                rule_id="run-tests-clean",
                when="When editing Python modules.",
                do="Run unit tests with -B.",
                skip="Skip for doc-only changes.",
                scope="project",
                cwd=project,
                state_dir=root / "state",
            )
            plan_ms.append((time.perf_counter() - started) * 1000)

        installed = install_skill(root=root / "skills")
        entry = Path(installed["skill_dir"]) / "scripts" / "agent-memory.py"
        env = {**os.environ, "CODEX_HOME": str(root / "codex"), "AGENT_MEMORY_STATE_DIR": str(root / "state")}
        cli_ms: list[float] = []
        for idx in range(15):
            started = time.perf_counter()
            res = subprocess.run(
                [sys.executable, "-B", "-S", str(entry), "rule", "list", "--cwd", str(project)],
                capture_output=True, text=True, encoding="utf-8", env=env, timeout=10, check=False,
            )
            dur = (time.perf_counter() - started) * 1000
            if idx >= 3:
                cli_ms.append(dur)
            if res.returncode != 0:
                raise AssertionError(res.stderr or res.stdout)
        return _p95(plan_ms), _p95(cli_ms)


def _p95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * 0.95) - 1)]


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2


def _enforce_local_budget(*, mode: str, plan_result: float, cli_result: float) -> None:
    if mode != "gate":
        return
    if plan_result > PLAN_BUDGET_MS:
        raise AssertionError(f"rule plan p95={plan_result}")
    if cli_result > SKILL_CLI_BUDGET_MS:
        raise AssertionError(f"skill cli p95={cli_result}")


if __name__ == "__main__":
    unittest.main()
