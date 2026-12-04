from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from agent_memory_sidecar.identity import ProjectIdentity
from agent_memory_sidecar.proposal import RuleProposal
from agent_memory_sidecar.rule_service import RuleService
from agent_memory_sidecar.skill import CLI_ENTRY, install_skill

PLAN_BUDGET_MS = 10.0
SKILL_CLI_BUDGET_MS = 150.0


class PerformanceTests(unittest.TestCase):
    @unittest.skipUnless(
        os.environ.get("AGENT_MEMORY_PERFORMANCE_MODE") in {"gate", "observe"},
        "performance requires an explicit gate or observation mode",
    )
    def test_rule_plan_and_self_contained_cli_p95(self) -> None:
        mode = os.environ["AGENT_MEMORY_PERFORMANCE_MODE"]
        rounds = 3
        plan_p95: list[float] = []
        cli_p95: list[float] = []
        for _ in range(rounds):
            p_ms, c_ms = _measure_p95()
            plan_p95.append(p_ms)
            cli_p95.append(c_ms)
        plan_result = _median(plan_p95)
        cli_result = _median(cli_p95)
        print(
            json.dumps(
                {
                    "contract_version": "agent_memory_performance_measurement_v2",
                    "mode": mode,
                    "per_turn_hook_overhead_ms": 0.0,
                    "rule_plan_p95_ms": plan_p95,
                    "skill_cli_p95_ms": cli_p95,
                    "decision_rule_plan_p95_ms": plan_result,
                    "decision_skill_cli_p95_ms": cli_result,
                },
                separators=(",", ":"),
            )
        )
        _enforce_local_budget(
            mode=mode,
            plan_result=plan_result,
            cli_result=cli_result,
            plan_p95=plan_p95,
            cli_p95=cli_p95,
        )

    def test_hosted_observation_does_not_claim_local_qualification(self) -> None:
        _enforce_local_budget(mode="observe", plan_result=50.0, cli_result=250.0, plan_p95=[50.0], cli_p95=[250.0])
        with self.assertRaises(AssertionError):
            _enforce_local_budget(mode="gate", plan_result=50.0, cli_result=250.0, plan_p95=[50.0], cli_p95=[250.0])


def _measure_p95() -> tuple[float, float]:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        project = root / "project"
        project.mkdir()
        (project / "AGENTS.md").write_text("# Project\n", encoding="utf-8")
        identity = ProjectIdentity(cwd=str(project), repo_root=str(project), branch=None, scope_key=str(project))
        service = RuleService(identity=identity, state_dir=root / "state")
        proposal = RuleProposal.from_payload(
            {
                "trigger": "When editing Python modules.",
                "action": "Run unit tests with -B.",
                "skip_boundary": "Skip for doc-only changes.",
                "scope": "project",
                "why": "Keep workspace clean.",
                "evidence": "Observed in project.",
                "instruction_target": "project_agents",
            }
        )
        plan_ms: list[float] = []
        for _ in range(30):
            started = time.perf_counter()
            service.plan_deploy(proposal=proposal)
            plan_ms.append((time.perf_counter() - started) * 1000)

        skill_plan = install_skill(root=root / "skills")
        entry = skill_plan.path / CLI_ENTRY
        env = {**os.environ, "CODEX_HOME": str(root / "codex"), "AGENT_MEMORY_STATE_DIR": str(root / "state")}
        cli_ms: list[float] = []
        for idx in range(20):
            started = time.perf_counter()
            completed = subprocess.run(
                [sys.executable, "-B", "-S", str(entry), "--cwd", str(project), "rule", "list"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=env,
                timeout=10,
                check=False,
            )
            dur = (time.perf_counter() - started) * 1000
            if idx >= 3:
                cli_ms.append(dur)
            if completed.returncode != 0:
                raise AssertionError(completed.stderr or completed.stdout)
        return _p95(plan_ms), _p95(cli_ms)


def _p95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * 0.95) - 1)]


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def _enforce_local_budget(
    *,
    mode: str,
    plan_result: float,
    cli_result: float,
    plan_p95: list[float],
    cli_p95: list[float],
) -> None:
    if mode != "gate":
        return
    if plan_result > PLAN_BUDGET_MS:
        raise AssertionError(f"rule plan p95 rounds={plan_p95} result={plan_result}")
    if cli_result > SKILL_CLI_BUDGET_MS:
        raise AssertionError(f"skill cli p95 rounds={cli_p95} result={cli_result}")


if __name__ == "__main__":
    unittest.main()
