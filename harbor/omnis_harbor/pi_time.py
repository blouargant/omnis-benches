"""Pi (32k output cap) told how much time is left, as omnis is.

omnis's Harbor adapter passes the task's time limit to omnis
(OMNIS_TURN_MAX_SECONDS), which adds a time-left note to each model call once
half of it is spent. On a slow provider omnis fails production-planning without
those notes (1/20) and passes with them. This adapter gives pi the same signal: a Pi extension whose
``context`` hook (fired before every model call) appends omnis's note, word for
word, with the same limit (task timeout x agent timeout multiplier - 60 s),
timed from the extension's load.
"""

import json
import shlex
import tomllib
from pathlib import Path, PurePosixPath

from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from omnis_harbor.pi32k import Pi32k

_EXTENSION = "time-notes.ts"
_REMOTE_DIR = PurePosixPath("/tmp/harbor-pi-agent")

# Same wording and thresholds as omnis agent/budget_plugin.go timeNote.
_EXTENSION_SOURCE = """export default function (pi: any) {
  const limitMs = %(limit_ms)d;
  const start = Date.now();
  const human = (ms: number) => ms < 120000
    ? `${Math.round(ms / 1000)} s`
    : `${Math.round(ms / 60000)} min`;
  const note = (): string => {
    const left = limitMs - (Date.now() - start);
    if (left > limitMs / 2) return "";
    if (left <= 0) return "[Time: this run is past its time limit and can be stopped at any moment. Write your final answer now with what you have.]";
    if (left <= limitMs / 5) return `[Time: about ${human(left)} left of this run's ${human(limitMs)} limit. Finish now: start no new review, delegation or long-running command; check only what is fast, then give your final answer.]`;
    return `[Time: about ${human(left)} left of this run's ${human(limitMs)} limit. Plan the rest to fit: prefer fast checks, and do not start work that cannot finish in time.]`;
  };
  pi.on("context", async (event: any) => {
    const text = note();
    if (!text) return undefined;
    const messages = event.messages;
    const last = messages[messages.length - 1];
    if (last && last.role === "user") {
      if (typeof last.content === "string") last.content = `${last.content}\\n\\n${text}`;
      else last.content = [...last.content, { type: "text", text }];
    } else {
      messages.push({ role: "user", content: text, timestamp: Date.now() });
    }
    return { messages };
  });
}
"""


class Pi32kTime(Pi32k):
    _time_extension: str | None = None

    def _time_limit_seconds(self) -> int:
        try:
            trial = json.loads((self.logs_dir.parent / "config.json").read_text())
            task = tomllib.loads((Path(trial["task"]["path"]) / "task.toml").read_text())
            limit = float(task["agent"]["timeout_sec"]) * float(trial.get("agent_timeout_multiplier") or 1.0)
        except (OSError, KeyError, ValueError, TypeError, tomllib.TOMLDecodeError):
            return 0
        return max(int(limit) - 60, 0)

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        secs = self._time_limit_seconds()
        if secs > 0:
            await self._ensure_config_dir(environment)
            path = (_REMOTE_DIR / _EXTENSION).as_posix()
            await self._upload_config_text(
                environment,
                content=_EXTENSION_SOURCE % {"limit_ms": secs * 1000},
                remote_path=path,
                filename=_EXTENSION,
            )
            self._time_extension = path
        await super().run(instruction, environment, context)

    def build_cli_flags(self) -> str:
        flags = super().build_cli_flags()
        if self._time_extension:
            flags = f"{flags} --extension {shlex.quote(self._time_extension)}".strip()
        return flags
