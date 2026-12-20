import io
import json

from gepa_omnis import llm
from gepa_omnis.ledger import Ledger


def test_from_spec_reads_key_env(tmp_path, monkeypatch):
    monkeypatch.setenv("MY_KEY", "secret")
    seen = {}

    def fake_open(req, timeout=0):
        seen["auth"] = req.headers["Authorization"]
        seen["url"] = req.full_url
        seen["model"] = json.loads(req.data)["model"]
        return io.BytesIO(json.dumps({"usage": {"prompt_tokens": 1000000, "completion_tokens": 1000000},
                                      "choices": [{"message": {"content": "hi"}}]}).encode())

    monkeypatch.setattr(llm.urllib.request, "urlopen", fake_open)
    ledger = Ledger(tmp_path / "l.jsonl")
    chat = llm.from_spec({"model": "kimi", "base_url": "https://x/v1/", "key_env": "MY_KEY",
                          "prices": [1.9, 9.5]}, ledger, "diagnose")
    assert chat("q") == "hi"
    assert seen == {"auth": "Bearer secret", "url": "https://x/v1/chat/completions", "model": "kimi"}
    assert abs(ledger.spent() - 11.4) < 1e-9 and ledger.by_kind() == {"diagnose": 11.4}
