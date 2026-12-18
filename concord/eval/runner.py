"""Run the matcher over generated datasets and collect metrics, timings and the ablation.

One `DatasetRun` per `(preset, seed, n)`: the dataset is generated, written to text the same way
`make-dataset` writes files, read back through the real ingest adapters, then matched once per
ablation step (S1, then +S2, then +S3). The full run is scored with every metric; ablation steps
keep the headline numbers. Timings are wall-clock milliseconds and are the only part of a run
that changes between repeats.
"""

import os
import platform
import sys
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from concord import __version__
from concord.agent import AGENT_VERSION, AgentPolicy, run_agent
from concord.eval.metrics import AgentMetrics, RunMetrics, agent_metrics, check_coverage, evaluate
from concord.eval.score import score
from concord.llm import LLMClient
from concord.match import (
    ALL_STAGES,
    MATCHER_VERSION,
    MatchConfig,
    inputs_from_texts,
    run_matcher,
)
from concord.models import Stage
from concord.synth import GENERATOR_VERSION, SynthConfig, generate, preset_config
from concord.synth.writer import dataset_texts

ABLATION: tuple[tuple[str, tuple[Stage, ...]], ...] = (
    ("S1", (Stage.S1,)),
    ("S1+S2", (Stage.S1, Stage.S2)),
    ("S1+S2+S3", (Stage.S1, Stage.S2, Stage.S3)),
)
"""Each step adds one stage. With an agent, `S1+S2+S3+agent` follows as a fourth step."""

AGENT_STEP = "S1+S2+S3+agent"


@dataclass(frozen=True)
class AgentSetup:
    """The agent to run after the matcher: a model client (None runs triage only) and its
    policy."""

    client: LLMClient | None
    policy: AgentPolicy = field(default_factory=AgentPolicy)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class AblationStep(_Frozen):
    stages: str
    records_matched: int
    match_rate_bps: int
    precision_bps: int
    recall_bps: int
    wrong: int
    match_ms: int


class DatasetRun(_Frozen):
    preset: str
    seed: int
    n_orders: int
    synth_config_hash: str
    as_of: str | None
    run_id: str
    """The matcher's run id for the full run (inputs, config and code versions)."""
    agent_run_id: str | None = None
    """With an agent, the run id of the extended run the metrics describe."""
    records: int
    generate_ms: int
    ingest_ms: int
    match_ms: int
    """Full run (all stages), matcher only."""
    metrics: RunMetrics
    """With an agent, these are the numbers after the agent."""
    ablation: tuple[AblationStep, ...]
    agent: AgentMetrics | None = None
    agent_ms: int = 0

    @property
    def records_per_second(self) -> int:
        """End to end: ingest plus the full match (and the agent, if it ran), rounded down."""
        elapsed = self.ingest_ms + self.match_ms + self.agent_ms
        return 0 if elapsed == 0 else self.records * 1000 // elapsed


def _ms(start: int) -> int:
    return (time.perf_counter_ns() - start) // 1_000_000


def run_dataset(
    preset: str,
    seed: int,
    n: int,
    config: MatchConfig | None = None,
    agent: AgentSetup | None = None,
    *,
    synth: SynthConfig | None = None,
    ablation: bool = True,
) -> DatasetRun:
    """Score one dataset. `config` sets thresholds; the stages are the ablation's to choose,
    so a config that restricts them is refused rather than silently overridden.

    `synth` replaces the preset's generator config (the noise sweep varies one knob of it);
    its `n_orders` must be `n`. With `ablation=False` only the full run is matched, so the
    ablation has a single step."""
    base = config or MatchConfig()
    if base.stages != ALL_STAGES:
        raise ValueError("run_dataset runs every ablation step itself; leave config.stages alone")
    if synth is not None and synth.n_orders != n:
        raise ValueError(f"synth.n_orders is {synth.n_orders}, not {n}")
    started = time.perf_counter_ns()
    synth_config = synth if synth is not None else preset_config(preset, n)
    dataset = generate(synth_config, seed)
    generate_ms = _ms(started)

    texts = dataset_texts(dataset)
    steps: list[AblationStep] = []
    full_ms = ingest_ms = agent_ms = 0
    metrics: RunMetrics | None = None
    agent_result: AgentMetrics | None = None
    run_id = ""
    agent_run_id: str | None = None
    for name, stages in ABLATION if ablation else ABLATION[-1:]:
        # Fresh inputs per step: they cache indexes on first use, and a step must not get
        # them for free from the one before.
        started = time.perf_counter_ns()
        inputs = inputs_from_texts(texts["ledger.csv"], texts["recon.json"], texts["bank.csv"])
        step_ingest_ms = _ms(started)
        cfg = base.model_copy(update={"stages": stages})
        started = time.perf_counter_ns()
        result = run_matcher(inputs, cfg)
        elapsed = _ms(started)
        check_coverage(inputs, result, dataset.truth)
        quick = score(result, dataset.truth)
        steps.append(
            AblationStep(
                stages=name,
                records_matched=sum(lp.records_matched for lp in quick.loops),
                match_rate_bps=quick.match_rate_bps,
                precision_bps=quick.precision_bps,
                recall_bps=quick.recall_bps,
                wrong=len(quick.wrong_matches),
                match_ms=elapsed,
            )
        )
        if stages == ABLATION[-1][1]:
            full_ms = elapsed
            ingest_ms = step_ingest_ms
            run_id = result.run_id
            metrics = evaluate(inputs, result, dataset.truth)
            if agent is not None:
                started = time.perf_counter_ns()
                agent_run = run_agent(inputs, result, agent.client, cfg, agent.policy)
                agent_ms = _ms(started)
                final = agent_run.result
                agent_run_id = final.run_id
                check_coverage(inputs, final, dataset.truth)
                quick = score(final, dataset.truth)
                steps.append(
                    AblationStep(
                        stages=AGENT_STEP,
                        records_matched=sum(lp.records_matched for lp in quick.loops),
                        match_rate_bps=quick.match_rate_bps,
                        precision_bps=quick.precision_bps,
                        recall_bps=quick.recall_bps,
                        wrong=len(quick.wrong_matches),
                        match_ms=elapsed + agent_ms,
                    )
                )
                metrics = evaluate(inputs, final, dataset.truth)
                agent_result = agent_metrics(agent_run, dataset.truth)
    assert metrics is not None
    as_of = dataset.truth.meta.as_of
    return DatasetRun(
        preset=preset,
        seed=seed,
        n_orders=n,
        synth_config_hash=synth_config.config_hash(),
        as_of=None if as_of is None else as_of.isoformat(),
        run_id=run_id,
        agent_run_id=agent_run_id,
        records=metrics.records,
        generate_ms=generate_ms,
        ingest_ms=ingest_ms,
        match_ms=full_ms,
        metrics=metrics,
        ablation=tuple(steps),
        agent=agent_result,
        agent_ms=agent_ms,
    )


def run_all(
    presets: Iterable[str],
    seeds: Iterable[int],
    n: int,
    config: MatchConfig | None = None,
    progress: Callable[[DatasetRun], None] | None = None,
    agent: AgentSetup | None = None,
) -> list[DatasetRun]:
    runs: list[DatasetRun] = []
    seed_list = list(seeds)
    for preset in presets:
        for seed in seed_list:
            run = run_dataset(preset, seed, n, config, agent)
            runs.append(run)
            if progress is not None:
                progress(run)
    return runs


def versions(agent: AgentSetup | None = None) -> dict[str, str]:
    found = {
        "code": __version__,
        "matcher": MATCHER_VERSION,
        "generator": GENERATOR_VERSION,
    }
    if agent is not None:
        found["agent"] = AGENT_VERSION
        found["agent_policy"] = agent.policy.policy_hash()
        found["model"] = agent.client.model if agent.client is not None else "none"
    return found


def machine() -> dict[str, str]:
    """CPU, memory and OS of this machine, for the report header. Best effort."""
    info = {
        "cpu": _cpu_name(),
        "logical_cpus": str(os.cpu_count() or 0),
        "memory": _memory(),
        "os": platform.platform(terse=True),
        "python": platform.python_version(),
    }
    return {k: v for k, v in info.items() if v}


def _cpu_name() -> str:
    if sys.platform == "win32":
        try:
            import winreg

            key = winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
            )
            value, _ = winreg.QueryValueEx(key, "ProcessorNameString")
            return str(value).strip()
        except OSError:
            return platform.processor()
    try:
        with Path("/proc/cpuinfo").open(encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor()


def _memory() -> str:
    total = 0
    if sys.platform == "win32":
        import ctypes

        class _Status(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = _Status()
        status.dwLength = ctypes.sizeof(_Status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            total = int(status.ullTotalPhys)
    else:
        try:
            with Path("/proc/meminfo").open(encoding="utf-8") as fh:
                for line in fh:
                    if line.startswith("MemTotal:"):
                        total = int(line.split()[1]) * 1024
                        break
        except (OSError, ValueError):
            pass
    return f"{(total + 2**29) // 2**30} GB" if total else ""
