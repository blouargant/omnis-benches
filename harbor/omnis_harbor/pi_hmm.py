"""Pi (32k output cap) with the HarnessMinusMinus extension (arXiv 2610.32813).

The extension (vendored, unmodified, in ``pi_harnessmm/``) adds a ``terminal``
tool: before calling it the model may write a ``<CHISEL_PLAN>`` of later
commands with guards on the previous command's receipt; commands whose guard
holds run without another model call. Default policy v6 (one eligible
candidate commits without a selector call; HARNESSMM_POLICY overrides it). ``bash`` stays available, as in the
upstream extension. Control arm: ``omnis_harbor.pi32k:Pi32k``.

Selector calls (several eligible candidates) go through the session model but
are not in pi's own usage; their tokens are in the tool results' ``details``.
"""

import json
import os
import shlex
from pathlib import Path, PurePosixPath

from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from omnis_harbor.pi32k import Pi32k

_LOCAL_DIR = Path(__file__).with_name("pi_harnessmm")
_REMOTE_DIR = PurePosixPath("/tmp/harbor-pi-agent/harnessmm")


class Pi32kHarnessMM(Pi32k):
    _hmm_extension: str | None = None

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        await self._ensure_config_dir(environment)
        remote = shlex.quote(_REMOTE_DIR.as_posix())
        await self.exec_as_agent(environment, command=f"mkdir -p {remote}")
        await environment.upload_dir(_LOCAL_DIR, _REMOTE_DIR.as_posix())
        if environment.default_user is not None:
            owner = shlex.quote(str(environment.default_user))
            await self.exec_as_root(environment, command=f"chown -R {owner} {remote}")
        self._hmm_extension = (_REMOTE_DIR / "extensions" / "harnessmm.ts").as_posix()
        if policy := os.environ.get("HARNESSMM_POLICY"):
            # The extension reads its policy from pi's environment when pi calls it;
            # a wrapper sets it first (the static import runs, loadPolicy does not).
            wrapper = (_REMOTE_DIR / "extensions" / "policy-wrapper.ts").as_posix()
            await self._upload_config_text(
                environment,
                content=f"process.env.HARNESSMM_POLICY = {json.dumps(policy)};\nexport {{ default }} from \"./harnessmm.ts\";\n",
                remote_path=wrapper,
                filename="policy-wrapper.ts",
            )
            self._hmm_extension = wrapper
        await super().run(instruction, environment, context)

    def build_cli_flags(self) -> str:
        flags = super().build_cli_flags()
        if self._hmm_extension:
            flags = f"{flags} --extension {shlex.quote(self._hmm_extension)}".strip()
        return flags


class Pi32kHarnessMMOnly(Pi32kHarnessMM):
    """Same, with pi's ``bash`` removed: ``terminal`` is the only shell tool.

    With ``bash`` available the model never called ``terminal`` (hmm-check-scc,
    2026-12-12: 58 bash calls, 0 terminal), so the bank was never authored. In
    the paper the guarded terminal is the harness's native shell tool.
    """

    def build_cli_flags(self) -> str:
        return f"{super().build_cli_flags()} --tools -bash".strip()
