# Model latency over 24 hours, Scaleway vs OVH AI Endpoints (2026-11-30 → 12-01)

Probe: `latency-probe/latency_probe.py --set ovh` (branch `feat/latency-ovh`),
48 rounds, one every 30 min, from 2026-11-30 18:32 to 2026-12-01 18:08 (CET).
Raw rows: `latency-ovh-2026-11-30.jsonl` (3,072 requests); run log:
`latency-probe/run-ovh-2026-11-30.log`.

Direct API calls on both sides, no gateway: the first test
(`latency-24h-2026-11-18.md`) showed the ChapsVision gateway adds well under a
second and is not the cause of the slow periods.

Same four requests as the first test (all streamed, a nonce in each):
**short** (~16 output tokens), **long** (400 output tokens), **agent_cold**
and **agent_warm** (a real omnis `coder` request, ~14–19k input tokens, 30
tools; the nonce at the start or at the end of the prompt).

| Model | Scaleway id | OVH id |
|---|---|---|
| gemma-4-26b (`simple`) | gemma-4-26b-a4b-it | gemma-4-26b-a4b |
| qwen3.6-35b (`balanced`) | qwen3.6-35b-a3b | qwen3.6-35b-a3b |
| qwen3.5-397b (`high`) | qwen3.5-397b-a17b | Qwen3.5-397B-A17B |
| deepseek-v4.1-flash | deepseek-v4.1-flash-1017 | DeepSeek-V4.1-Flash-1017 |
| qwen3.8-27b | qwen3.8-27b | Qwen3.8-27B |
| gpt-oss-120b | gpt-oss-120b | gpt-oss-120b |
| llama-3.3-70b | llama-3.3-70b-instruct | Meta-Llama-3_3-70B-Instruct |
| mistral-small-3.2 | mistral-small-3.2-24b-instruct-2506 | Mistral-Small-3.2-24B-Instruct-2506 |

Only on OVH: Qwen3.6-27B, gpt-oss-20b, Qwen3.5-9B, Nemotron. Only on Scaleway:
glm-5.3, mistral-medium-3.5, qwen3-235b, deepseek-v4-flash-0731.

## Failures

34 of 3,072 requests failed:

- **33 OVH empty responses**: gemma-4-26b (15 of 192) and qwen3.6-35b (18 of
  192). The connection stayed open ~30 s and closed with no content and no
  error. All between 00:00 and 07:00, 12 of them at 04h. Looks like a cold
  start or scale-down at night. Not seen on any other OVH model, nor on
  Scaleway. The probe first counted these as successes; it now counts an empty
  stream as a failure (the summary reclassifies the rows already written).
- 1 Scaleway HTTP 502 (gpt-oss-120b, agent_warm, 15:35).

## Median times over the 24 hours

Total time in seconds, Scaleway / OVH. **Bold** = clearly faster (paired by
round, the faster host wins at least 3 rounds in 4).

| Model | short | long | agent_cold | agent_warm |
|---|---|---|---|---|
| gemma-4-26b | 0.30 / 0.42 | 3.1 / 3.1 | **4.4** / 16.7 | **2.9** / 11.1 |
| qwen3.6-35b | **0.25** / 0.41 | **1.9** / 2.7 | **3.2** / 5.6 | **2.6** / 4.7 |
| qwen3.5-397b | 0.45 / 0.39 | 7.3 / **2.3** | 5.8 / **2.2** | 5.2 / **2.2** |
| deepseek-v4.1-flash | 0.65 / **0.29** | 3.3 / 2.7 | 5.4 / **3.5** | 4.9 / **3.3** |
| qwen3.8-27b | 0.31 / 0.36 | 3.1 / 2.8 | 5.1 / **4.0** | 4.8 / 4.0 |
| gpt-oss-120b | 0.32 / 0.61 | **3.4** / 7.0 | **5.8** / 9.4 | **6.1** / 10.7 |
| llama-3.3-70b | 0.16 / 0.18 | 4.5 / 18.1 | **3.6** / 6.3 | 2.8 / 5.9 |
| mistral-small-3.2 | 0.92 / **0.24** | **3.8** / 13.3 | 2.6 / 3.0 | 3.7 / 3.1 |

## Why: generation speed, and what the model is asked to do

Median generation speed after the first token (output tokens / s), Scaleway / OVH:

| Model | long | agent |
|---|---|---|
| gemma-4-26b | 138 / 142 | 100 / 108 |
| qwen3.6-35b | 236 / 175 | 222 / 167 |
| qwen3.5-397b | **59 / 201** | **59 / 193** |
| deepseek-v4.1-flash | 168 / 156 | 139 / 193 |
| qwen3.8-27b | 148 / 164 | 139 / 171 |
| gpt-oss-120b | **135 / 59** | **122 / 59** |
| llama-3.3-70b | **95 / 22** | **91 / 75** |
| mistral-small-3.2 | **152 / 31** | **145 / 33** |

- **gemma-4-26b**: same speed on both hosts. OVH is slower on agent requests
  only because the model **reasons by default there**: 1,352 output tokens
  (482 of them reasoning) against 302 on Scaleway, which does not reason. With
  reasoning switched off on OVH (not tested) the two should be close.
- **qwen3.5-397b**: OVH generates 3.4× faster, and also answers with less
  reasoning on the long request (208 reasoning chunks against 400).
- **gpt-oss-120b, llama-3.3-70b, mistral-small-3.2**: OVH generates 2–5×
  slower. On mistral's agent requests it does not show, because the answer is
  ~30 tokens.
- **qwen3.6-35b**: Scaleway ~30 % faster, plus the night-time empty responses
  on OVH.

## Time of day

Median total of the long and agent requests, night (00–08h) and working day
(09–18h), with the daytime p90:

| Model | Scaleway night / day (p90) | OVH night / day (p90) |
|---|---|---|
| gemma-4-26b | 2.3 / 5.7 (12.2) | 8.3 / 10.4 (21.4) |
| qwen3.6-35b | 2.2 / 2.9 (5.0) | 4.3 / 3.7 (6.2) |
| qwen3.5-397b | 3.8 / **9.4** (15.1) | 2.3 / 2.2 (3.1) |
| deepseek-v4.1-flash | 3.2 / **16.7** (44.9) | 2.4 / 4.3 (6.6) |
| qwen3.8-27b | 4.2 / 5.6 (8.7) | 3.5 / 3.7 (5.2) |
| gpt-oss-120b | 3.7 / 8.7 (19.5) | 6.2 / **24.5** (46.1) |
| llama-3.3-70b | 4.2 / 5.5 (14.1) | 4.8 / 8.3 (28.4) |
| mistral-small-3.2 | 3.0 / 4.1 (13.4) | 3.6 / 4.6 (19.1) |

- **Scaleway** slows down again during office hours, as in the first test:
  deepseek ×5 (p90 45 s, first token up to 26 s at 12h), qwen3.5-397b and
  gemma ×2.5.
- **OVH is flat** for qwen3.5-397b, qwen3.6, qwen3.8 and, mostly, deepseek.
  Its weak point is **gpt-oss-120b**, ×4 in the day (long requests at 30–36 s
  from 10h to 17h), and llama, which is erratic all day.

## Prompt cache

Only OVH qwen3.6-35b reports cached tokens (98 % on agent_warm). The others
report none on either host. That means "not reported", not necessarily "no
cache".

## Conclusions

- For **`high` (qwen3.5-397b)** and **deepseek-v4.1-flash**, OVH is clearly
  better: 2–3× faster, and stable through the day where Scaleway degrades.
  These are the two models whose slow periods triggered this study.
- **qwen3.8-27b** is slightly faster on OVH and steadier.
- For **`balanced` (qwen3.6-35b)** and **`simple` (gemma-4-26b)**, Scaleway is
  better. On OVH, qwen3.6 is ~30 % slower and both models returned empty
  responses at night (8–9 % of night requests). gemma also reasons by default
  on OVH.
- **gpt-oss-120b, llama-3.3-70b, mistral-small-3.2** are slower on OVH (2–5×
  slower generation; gpt-oss strongly degraded in the day).
- One 24-hour sample, on a Monday evening to Tuesday. The pattern matches the
  first test on the Scaleway side, but OVH's daily load is measured once.
  Prices and output quality are not compared here.
