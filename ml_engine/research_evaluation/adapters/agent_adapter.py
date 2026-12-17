"""Adapters for the multi-agent studies (4 and 7)."""

from __future__ import annotations

import time
from typing import Any

from ml_engine.multi_agent.experiment import (
    ExperimentConfig as MultiAgentConfig,
)
from ml_engine.multi_agent.experiment import (
    run_experiment as run_multi_agent,
)
from ml_engine.research_evaluation.adapters.shared import multi_agent_metrics
from ml_engine.research_evaluation.common import (
    ExperimentSkipped,
    ExperimentSpec,
    system_record,
    trial_record,
)

HARD_REGIME = {
    "n_cases": 200,
    "signal_strength": 0.55,
    "noise": 1.1,
}
SCENARIO_IDS = (
    "threat_only",
    "behavior_only",
    "graph_only",
    "multi_all",
    "multi_no_graph",
    "multi_no_behavior",
    "multi_no_threat",
    "multi_stale_graph",
)


def _run(seed: int, experiment_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    config = MultiAgentConfig(
        experiment_id=experiment_id,
        seed=seed,
        **HARD_REGIME,
    )
    record = run_multi_agent(config, write=False)
    scenarios = {
        str(item["scenario"]): item for item in record.get("scenarios", [])
    }
    missing = [name for name in SCENARIO_IDS if name not in scenarios]
    if missing:
        raise ExperimentSkipped(
            "multi-agent result is missing scenarios: " + ", ".join(missing)
        )
    return record, scenarios


def _systems(scenarios: dict[str, dict[str, Any]], names: tuple[str, ...]) -> dict[str, dict[str, Any]]:
    systems: dict[str, dict[str, Any]] = {}
    for name in names:
        scenario = scenarios[name]
        systems[name] = system_record(
            name,
            multi_agent_metrics(scenario),
            meta={
                "scenario": name,
                "kind": scenario.get("kind"),
                "cases": scenario.get("cases"),
                "threshold": scenario.get("threshold"),
                "agent_invocations": scenario.get("agent_invocations"),
                "messages": scenario.get("messages"),
                "wall_seconds": scenario.get("wall_seconds"),
            },
        )
    return systems


def run_experiment_4(seed: int, settings: Any) -> dict[str, Any]:
    """Behavioral agent versus non-behavioral threat and graph agents."""
    started = time.perf_counter()
    record, scenarios = _run(seed, "exp04-behavioral-vs-nonbehavioral")
    names = ("behavior_only", "threat_only", "graph_only", "multi_all")
    return trial_record(
        experiment_id="exp04-behavioral-vs-nonbehavioral",
        seed=seed,
        status="completed",
        systems=_systems(scenarios, names),
        duration_seconds=time.perf_counter() - started,
        meta={
            "config": record.get("config"),
            "config_hash": record.get("config_hash"),
            "dataset_hash": record.get("dataset_hash"),
            "regime": dict(HARD_REGIME),
            "behavioral_proxy": (
                "The behavior agent inside the multi-agent study is the closest "
                "available behavioral proxy; ml_engine/behavioral_analysis "
                "contains no implementation modules."
            ),
        },
    )


def run_experiment_7(seed: int, settings: Any) -> dict[str, Any]:
    """Single agents, multi-agent collaboration and leave-one-agent-out ablations."""
    started = time.perf_counter()
    record, scenarios = _run(seed, "exp07-single-vs-multi-agent")
    return trial_record(
        experiment_id="exp07-single-vs-multi-agent",
        seed=seed,
        status="completed",
        systems=_systems(scenarios, SCENARIO_IDS),
        duration_seconds=time.perf_counter() - started,
        meta={
            "config": record.get("config"),
            "config_hash": record.get("config_hash"),
            "dataset_hash": record.get("dataset_hash"),
            "regime": dict(HARD_REGIME),
            "regime_selection_note": (
                "The 0.55 signal / 1.1 noise regime was selected after one probe "
                "seed to avoid a saturated comparison. It is a researcher degree "
                "of freedom; the result is exploratory, not a pre-registered "
                "population estimate."
            ),
        },
    )


EXP4 = ExperimentSpec(
    experiment_id="exp04-behavioral-vs-nonbehavioral",
    title="Experiment 4 - Behavioral versus non-behavioral classification",
    hypothesis=(
        "The behavioral agent will perform differently from the threat and "
        "graph agents when each sees only its own evidence slice."
    ),
    default_seeds=tuple(range(101, 111)),
    quick_seeds=(101, 102),
    run_trial=run_experiment_4,
    order=4,
    comparisons=(
        (
            "behavior_only",
            "threat_only",
            "f1_macro",
            "Behavior agent minus threat agent",
        ),
        (
            "behavior_only",
            "graph_only",
            "f1_macro",
            "Behavior agent minus graph agent",
        ),
        (
            "multi_all",
            "behavior_only",
            "f1_macro",
            "Full multi-agent minus behavior-only",
        ),
    ),
    protocol={
        "regime": {"signal_strength": 0.55, "noise": 1.1, "n_cases": 200},
        "systems": (
            "Threat, behavior and graph agents each receive only their own "
            "evidence slice; multi_all fuses all three."
        ),
        "split": "one synthetic case set per seed, scored in place",
        "primary_metric": "binary macro-F1 on scored cases",
        "proxy_note": (
            "The multi-agent behavior agent is used as the behavioral proxy "
            "because no separate behavioral-analysis implementation exists."
        ),
    },
    limitations=(
        "The behavioral proxy is the multi-agent behavior agent, not a "
        "standalone behavioral-analysis module.",
        "All evidence is synthetic; the agents are advisory and do not change "
        "permissions.",
    ),
)


EXP7 = ExperimentSpec(
    experiment_id="exp07-single-vs-multi-agent",
    title="Experiment 7 - Single-agent versus multi-agent classification",
    hypothesis=(
        "Collaborative fusion will improve binary macro-F1 over the best single "
        "agent, and removing an informative agent will reduce that advantage."
    ),
    default_seeds=tuple(range(101, 111)),
    quick_seeds=(101, 102),
    run_trial=run_experiment_7,
    order=7,
    comparisons=tuple(
        (
            "multi_all",
            comparator,
            "f1_macro",
            f"Full multi-agent minus {comparator}",
        )
        for comparator in (
            "threat_only",
            "behavior_only",
            "graph_only",
            "multi_no_graph",
            "multi_no_behavior",
            "multi_no_threat",
            "multi_stale_graph",
        )
    ),
    protocol={
        "regime": {"signal_strength": 0.55, "noise": 1.1, "n_cases": 200},
        "systems": list(SCENARIO_IDS),
        "split": "one synthetic case set per seed, scored in place",
        "primary_metric": "binary macro-F1 on scored cases",
        "secondary_metrics": (
            "unknown rate, review rate, pairwise disagreement, latency and "
            "agent invocations per case"
        ),
        "regime_note": (
            "The regime was chosen with one probe seed after the default regime "
            "produced near-ceiling scores. Treat the result as exploratory."
        ),
    },
    limitations=(
        "The hard regime was selected with one probe seed, so it is a "
        "researcher degree of freedom.",
        "Three unrelated tests in ml_engine/multi_agent were failing before "
        "this research harness was added; the probe runs themselves completed.",
        "All cases and agents are synthetic and advisory.",
    ),
)
