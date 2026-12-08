"""Pi with the model's real output cap.

Harbor's Pi adapter declares only the model id for a custom endpoint, so Pi
falls back to its default maxTokens (16,384). omnis runs with the gateway's
32,768 for deepseek-v4.1-flash-scaleway; this adapter gives Pi the same cap
(PI_MAX_TOKENS overrides it).
"""

import json
import os
from typing import Any

from harbor.agents.installed.pi import Pi


class Pi32k(Pi):
    def _build_custom_models_json(self, access, model_id) -> dict[str, Any] | None:
        out = super()._build_custom_models_json(access, model_id)
        if out:
            for provider in out.get("providers", {}).values():
                for model in provider.get("models", []):
                    model["maxTokens"] = int(os.environ.get("PI_MAX_TOKENS", "32768"))
        return out

    async def run(self, instruction, environment, context) -> None:
        # PI_MAX_RETRIES: more agent-level retries (default 3). Verda answers
        # 429 "tenant rpm" under parallel trials; pi's 3 retries ended every
        # trial within a minute (study-tb4-verda-pi-k3, 2026-12-07).
        if retries := os.environ.get("PI_MAX_RETRIES"):
            await self._ensure_config_dir(environment)
            await self._upload_config_text(
                environment,
                content=json.dumps({"retry": {"maxRetries": int(retries), "maxAgentDelayMs": 60000}}),
                remote_path="/tmp/harbor-pi-agent/settings.json",
                filename="settings.json",
            )
        await super().run(instruction, environment, context)
