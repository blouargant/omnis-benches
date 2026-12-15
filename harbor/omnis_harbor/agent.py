"""omnis as a Harbor installed agent (Harbor imports this module; it is the one
place in omnis-benches that depends on a third-party package — Harbor itself).

Usage (see ../README.md):

    harbor run -p <task dir> \
        -a omnis_harbor.agent:OmnisAgent --ak variant=full \
        -m openai/<model> ...

What it does, per trial:

* install  — builds (once, cached on the host) a static omnis CLI from a pinned
  omnis git ref + a bench *system config layer* (make_sysconf.py), uploads both
  into the sandbox under /installed-agent/.
* run      — ``omnis -d < instruction`` (one-shot CLI, prompt on stdin so an
  instruction starting with "-" is never parsed as a flag; stdin is then at EOF,
  so an ``ask_user`` the agent raises is answered "cancelled" rather than
  hanging). Env: OMNIS_SYSTEM_CONFIG_DIR (never OMNIS_CONFIG_PATH),
  OMNIS_HOME under /logs/agent (logs come back to the host),
  OMNIS_NON_INTERACTIVE=1, start squad per variant (coding, knowledge,
  or none = the router), curator + update check off.
* post-run — tokens and cost from omnis's own event log (usage.py).
"""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
import sys
import threading
import tomllib
from pathlib import Path
from typing import Literal, override

from pydantic import Field

from harbor.agents.capabilities import AgentCapabilities
from harbor.agents.installed.base import BaseInstalledAgent, with_prompt_template
from harbor.agents.model_connection import ModelConnectionSpec
from harbor.agents.options import InstalledAgentOptions
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext, ModelUsage

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
import make_sysconf  # noqa: E402
from omnis_harbor import usage  # noqa: E402

REMOTE = "/installed-agent/omnis-bench"
CACHE = Path(os.environ.get("OMNIS_HARBOR_CACHE", Path.home() / ".cache/omnis-benches/harbor"))
_build_lock = threading.Lock()


class OmnisOptions(InstalledAgentOptions):
    variant: Literal["full", "lean", "full-noreview", "general", "knowledge", "advised"] = Field(default="full", description="full = shipped Coding squad; full-noreview = full without the reviewer; lean = coder alone, fs+tests; general = router on (non-coding tasks); knowledge = Knowledge squad; advised = adv_lead (+ Sonnet advisors, see advisors / leader_model).")
    advisors: Literal["none", "full", "advice"] = Field(default="none", description="variant advised: none = the leader alone; full = planner, checker and a mentor that acts; advice = same, mentor advises only.")
    force_resume: bool = Field(default=False, description="variant advised: advisors resume their latest session on every call (agent.json resume: always) and Sonnet caches for 1 h. Needs an omnis ref with that option (bench/forced-resume).")
    leader_model: Literal["deepseek", "sonnet"] = Field(default="deepseek", description="variant advised: the leader's model (deepseek = the bench model on OPENAI_*, sonnet = shipped premium on ADVISOR_*).")
    omnis_ref: str = Field(default="HEAD", description="omnis git ref to build.")
    omnis_repo: str = Field(default=str(ROOT.parent.parent / "omnis"), description="Path to the omnis checkout (read-only: git archive).")
    in_price: float = Field(default=0.0, description="$ per M input tokens.")
    out_price: float = Field(default=0.0, description="$ per M output tokens.")
    cache_price: float | None = Field(default=None, description="$ per M cached input tokens (default: input price).")
    context_length: int = Field(default=200000)
    auto_compact_window: int = Field(default=0, description="models.json auto_compact_window for the bench model (0 = omnis default): compact earlier than the window.")
    max_output_tokens: int = Field(default=32768, description="The gateway's output cap for deepseek-v4.1-flash is 32768.")
    tiered: bool = Field(default=False, description="Keep the shipped model tiers (production) instead of one model for every agent; cost priced per agent.")
    shape: str = Field(default="", description="squad-bench/shapes.json arm applied as a user-layer overlay (empty = shipped shape).")
    prompt_arm: str = Field(default="", description="make_sysconf.PROMPT_ARMS: '' = shipped prompts; concise = short text, no turn ending on an announced action; explore = deliver once every requirement is met; batch = several variants per script, not one call each; stops = names the four early-stop endings.")
    stop_judge: bool = Field(default=False, description="Set OMNIS_STOP_JUDGE=1: the unattended auto-continue asks a judge model instead of prose regexes.")
    judge_model: str = Field(default="", description="Model id of the stop judge (catalogue entry 'judge', stop_judge_model_ref). Empty = omnis falls back to eval_model_ref.")
    judge_max_output_tokens: int = Field(default=16384)
    judge_own_provider: bool = Field(default=False, description="The judge uses its own endpoint: JUDGE_BASE_URL / JUDGE_API_KEY are read from the host environment (values never stored).")
    judge_prices: str = Field(default="", description="IN,OUT[,CACHE] $/M for the judge.")
    time_notes: bool = Field(default=True, description="Tell omnis the task's time limit (OMNIS_TURN_MAX_SECONDS, time-left notes). False = no time notes (ablation).")
    time_signal: str = Field(default="", description="OMNIS_TIME_SIGNAL value ('continuous' = elapsed time on every model call, idea 4). Empty = omnis default.")
    timeout_multiplier: float = Field(default=1.0, description="Same value as harbor's --agent-timeout-multiplier, so omnis's time-left notes match the real limit (run.sh AGENT_TIMEOUT_MULT sets both).")


def _run(cmd: list[str], **kw) -> str:
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw).stdout


def _judge(opts: OmnisOptions) -> dict | None:
    if not opts.judge_model:
        return None
    return {"model": opts.judge_model, "max_output_tokens": opts.judge_max_output_tokens,
            "prices": opts.judge_prices, "own_provider": opts.judge_own_provider}


def judge_env(opts: OmnisOptions, environ=None) -> dict[str, str]:
    """JUDGE_BASE_URL / JUDGE_API_KEY for a judge on its own provider (host env
    -> omnis process env); {} otherwise. Values never reach argv or metadata."""
    if not (opts.judge_model and opts.judge_own_provider):
        return {}
    environ = os.environ if environ is None else environ
    missing = [k for k in ("JUDGE_BASE_URL", "JUDGE_API_KEY") if not environ.get(k)]
    if missing:
        raise ValueError(f"judge on its own provider needs {' and '.join(missing)} in the host environment (run.sh JUDGE_URL / JUDGE_KEY_VAR)")
    return {k: environ[k] for k in ("JUDGE_BASE_URL", "JUDGE_API_KEY")}


def advisor_env(opts: OmnisOptions, environ=None) -> dict[str, str]:
    """ADVISOR_BASE_URL / ADVISOR_API_KEY (the gateway, for the Sonnet entry)
    for the advised variant, from the host env; {} otherwise."""
    if opts.variant != "advised":
        return {}
    environ = os.environ if environ is None else environ
    keys = ("ADVISOR_BASE_URL", "ADVISOR_API_KEY")
    missing = [k for k in keys if not environ.get(k)]
    if missing:
        raise ValueError(f"variant advised needs {' and '.join(missing)} in the host environment (run.sh sets them from the gateway's OPENAI_*)")
    return {k: environ[k] for k in keys}


def _shipped_models(src_tar: Path) -> dict:
    import tarfile
    with tarfile.open(src_tar) as tf:
        return json.loads(tf.extractfile("config/models.json").read())


def prepare(opts: OmnisOptions, model: str) -> tuple[Path, Path, str]:
    """Host side: (omnis binary, sysconf dir, version). Cached by inputs."""
    with _build_lock:
        env = {**os.environ, "OMNIS_REPO": opts.omnis_repo, "OMNIS_REF": opts.omnis_ref,
               "OMNIS_HARBOR_CACHE": str(CACHE)}
        build_dir = Path(_run([str(ROOT / "build-omnis.sh")], env=env).strip().splitlines()[-1])
        version = (build_dir / "VERSION").read_text().strip()
        if opts.variant == "advised":
            models = make_sysconf.advised_models(
                _shipped_models(build_dir / "src.tar"), deepseek_model=model, in_price=opts.in_price,
                out_price=opts.out_price, cache_price=opts.cache_price,
                context_length=opts.context_length, max_output_tokens=opts.max_output_tokens,
                leader_model=opts.leader_model, force_resume=opts.force_resume)
        else:
            models = None if opts.tiered else make_sysconf.bench_models(
                model, context_length=opts.context_length, max_output_tokens=opts.max_output_tokens,
                in_price=opts.in_price, out_price=opts.out_price, cache_price=opts.cache_price,
                auto_compact_window=opts.auto_compact_window)
        key = hashlib.sha256(json.dumps([version, opts.variant, models, opts.tiered, opts.shape, opts.prompt_arm,
                                         opts.advisors, opts.leader_model, opts.force_resume,
                                         opts.judge_model, opts.judge_max_output_tokens, opts.judge_prices, opts.judge_own_provider],
                                        sort_keys=True).encode()
                             + (ROOT / "make_sysconf.py").read_bytes()
                             + (ROOT.parent / "squad-bench" / "shapes.json").read_bytes()).hexdigest()[:12]
        arm = (f"-{opts.advisors}-{opts.leader_model}{'-resume' if opts.force_resume else ''}"
               if opts.variant == "advised" else "")
        sysconf = CACHE / (f"sysconf-{opts.variant}{arm}{'-' + opts.shape if opts.shape else ''}"
                           f"{'-' + opts.prompt_arm if opts.prompt_arm else ''}-{key}")
        if not (sysconf / "BENCH_VARIANT").exists():
            make_sysconf.build(build_dir / "src.tar", sysconf, opts.variant, models, shape=opts.shape,
                               prompt_arm=opts.prompt_arm, judge=_judge(opts),
                               advisors=opts.advisors, leader_model=opts.leader_model,
                               force_resume=opts.force_resume)
        return build_dir / "omnis", sysconf, version


class OmnisAgent(BaseInstalledAgent):
    capabilities = AgentCapabilities()
    MODEL_CONNECTION = ModelConnectionSpec(passthrough=True)
    options_model = OmnisOptions
    options: OmnisOptions

    @staticmethod
    @override
    def name() -> str:
        return "omnis"

    @property
    def _model_id(self) -> str:
        m = self.model_name or ""
        return m.split("/", 1)[1] if "/" in m else m

    @override
    def get_version_command(self) -> str | None:
        return f"{REMOTE}/omnis version"

    @override
    def parse_version(self, stdout: str) -> str:
        return stdout.strip().splitlines()[-1].strip()

    @override
    async def install(self, environment: BaseEnvironment) -> None:
        binary, sysconf, version = prepare(self.options, self._model_id)
        self._omnis_version = version
        self._sysconf = sysconf
        await self.exec_as_root(environment, command=f"mkdir -p {REMOTE}")
        await environment.upload_file(binary, f"{REMOTE}/omnis")
        await environment.upload_dir(sysconf, f"{REMOTE}/sysconf")
        await self.exec_as_root(
            environment,
            command=f"chmod -R a+rX {REMOTE} && chmod 755 {REMOTE}/omnis && {REMOTE}/omnis version",
        )

    def _env(self) -> dict[str, str]:
        access = self.model_connection
        if not access.configured_base_url or not access.api_key:
            raise ValueError("omnis needs OPENAI_BASE_URL and OPENAI_API_KEY (model connection)")
        return {
            "OPENAI_BASE_URL": access.configured_base_url,
            "OPENAI_API_KEY": access.api_key,
            "OMNIS_SYSTEM_CONFIG_DIR": f"{REMOTE}/sysconf",
            "OMNIS_HOME": "/logs/agent/omnis-home",
            "OMNIS_AGENTSKILLS_DIR": "",
            "OMNIS_NON_INTERACTIVE": "1",
            "OMNIS_CURATOR_ENABLED": "false",
            "OMNIS_UPDATE_CHECK": "false",
            **self._squad_env(),
            **self._time_limit_env(),
            **({"OMNIS_STOP_JUDGE": "1"} if self.options.stop_judge else {}),
            **({"OMNIS_TIME_SIGNAL": self.options.time_signal} if self.options.time_signal else {}),
            **judge_env(self.options),
            **advisor_env(self.options),
        }

    def _squad_env(self) -> dict[str, str]:
        """Start squad per variant (general: none — the router takes every task)
        and the web-search key for the non-coding variants (host env SERPER_KEY,
        forwarded only when set; omnis then falls back to DuckDuckGo)."""
        v = self.options.variant
        if v == "advised":
            return {"OMNIS_START_SQUAD": "advised"}
        if v in make_sysconf.CODING_VARIANTS:
            return {"OMNIS_START_SQUAD": "coding"}
        env = {"OMNIS_START_SQUAD": "knowledge"} if v == "knowledge" else {}
        if os.environ.get("SERPER_KEY"):
            env["SERPER_KEY"] = os.environ["SERPER_KEY"]
        return env

    def _time_limit_env(self) -> dict[str, str]:
        """Tell omnis the task's agent time limit (omnis turn_budget max_seconds).

        The agent is killed at the task's ``[agent] timeout_sec``; omnis then tells
        its agents how much time is left once half is spent, so they stop starting
        work that cannot finish (4 of 9 full trials hit the limit in the
        2026-11-07 smokes). Read from the trial's config.json → task.toml, with a
        60 s margin for startup and the final answer. Absent/unreadable ⇒ no limit.
        """
        if not self.options.time_notes:
            return {}
        try:
            trial = json.loads((self.logs_dir.parent / "config.json").read_text())
            task = tomllib.loads((Path(trial["task"]["path"]) / "task.toml").read_text())
            limit = float(task["agent"]["timeout_sec"]) * self.options.timeout_multiplier
        except (OSError, KeyError, ValueError, TypeError, tomllib.TOMLDecodeError):
            return {}
        secs = int(limit) - 60
        return {"OMNIS_TURN_MAX_SECONDS": str(secs)} if secs > 0 else {}

    @override
    @with_prompt_template
    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        local = self.logs_dir / "instruction.md"
        local.write_text(instruction)
        await environment.upload_file(local, f"{REMOTE}/instruction.md")
        await self.exec_as_root(environment, command=f"chmod a+r {REMOTE}/instruction.md")
        await self.exec_as_agent(
            environment,
            command=(
                "mkdir -p /logs/agent/omnis-home; "
                + make_sysconf.overlay_seed_cmd(f"{REMOTE}/sysconf", "/logs/agent/omnis-home") + "; "
                f"{REMOTE}/omnis -d < {REMOTE}/instruction.md "
                "> /logs/agent/omnis.txt 2> /logs/agent/omnis.stderr; "
                "rc=$?; echo \"omnis exit $rc\" >> /logs/agent/omnis.stderr; exit $rc"
            ),
            env=self._env(),
        )

    @override
    def populate_context_post_run(self, context: AgentContext) -> None:
        u = usage.parse_dir(self.logs_dir / "omnis-home")
        t = u["total"]
        o = self.options
        if o.tiered or o.variant == "advised":
            prices = usage.agent_prices(self._sysconf)
            lead = "adv_lead" if o.variant == "advised" else "coder"
            default = prices.get(lead, (o.in_price, o.out_price, o.cache_price))
        else:
            prices = {k: v for k, v in usage.agent_prices(self._sysconf).items() if k == "stop_judge"}
            default = (o.in_price, o.out_price, o.cache_price)
        split = usage.cost_split(u["agents"], prices, default)
        usd = sum(split.values())
        context.n_input_tokens = t["prompt"]
        context.n_cache_tokens = t["cached"]
        context.n_output_tokens = t["output"]
        context.cost_usd = usd
        context.model_usage = {self._model_id: ModelUsage(
            n_input_tokens=t["prompt"], n_cache_tokens=t["cached"],
            n_output_tokens=t["output"], cost_usd=usd)}
        context.metadata = {
            "harness": "omnis", "variant": o.variant, "tiered": o.tiered, "shape": o.shape, "prompt_arm": o.prompt_arm, "stop_judge": o.stop_judge, "time_signal": o.time_signal, "auto_compact_window": o.auto_compact_window,
            "omnis_version": getattr(self, "_omnis_version", None),
            "model_calls": t["calls"], "tool_calls": u["tool_calls"],
            "agents": u["agents"],
            "advisors": o.advisors if o.variant == "advised" else None,
            "leader_model": o.leader_model if o.variant == "advised" else None,
            "force_resume": o.force_resume,
            "cost_by_agent": split, "tool_counts": u["tool_counts"], "advisor_calls": u["advisor_calls"],
        }
        (self.logs_dir / "omnis-usage.json").write_text(json.dumps(
            {**u, "cost_usd": usd, "variant": o.variant}, indent=2))
