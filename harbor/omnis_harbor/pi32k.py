"""Pi with the model's real output cap.

Harbor's Pi adapter declares only the model id for a custom endpoint, so Pi
falls back to its default maxTokens (16,384). omnis runs with the gateway's
32,768 for deepseek-v4.1-flash-scaleway; this adapter gives Pi the same cap
(PI_MAX_TOKENS overrides it).
"""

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
