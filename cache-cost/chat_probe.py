#!/usr/bin/env python3
"""Replay scripted multi-turn chats on DeepSeek v4.1 Flash, directly at
Scaleway and OVH (no gateway), and record the usage of every call.

Each conversation keeps its whole history (the model's real answers), so the
prompt grows turn after turn: the traffic shape of a plain chat. The system
prompt is the same for every conversation, as for one assistant serving many
users.

Usage: chat_probe.py --out chat.jsonl [--providers scaleway,ovh] [--convs N]
Reads SCALEWAY_API_BASE_URL, SCALEWAY_API_KEY, OVH_KEY from ../.env.
"""
import argparse, json, os, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
OVH_BASE = "https://oai.endpoints.kepler.ai.cloud.ovh.net/v1"


def load_env():
    env = dict(os.environ)
    p = os.path.join(HERE, "..", ".env")
    if os.path.exists(p):
        for line in open(p):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return env


def endpoints(env):
    return {
        "scaleway": (env["SCALEWAY_API_BASE_URL"].rstrip("/"), env["SCALEWAY_API_KEY"], "deepseek-v4.1-flash-1017"),
        "ovh": (env.get("OVH_AI_ENDPOINTS_BASE_URL", OVH_BASE).rstrip("/"), env["OVH_KEY"], "DeepSeek-V4.1-Flash-1017"),
    }


SYSTEM = """You are the internal assistant of a mid-sized French software company (about 400 people).
You answer employees' questions about engineering practice, IT, HR processes and general knowledge.

Rules:
- Answer in the language of the question.
- Be concise: at most 8 short paragraphs or an equivalent list. No preamble.
- When you are not sure, say so and say what would settle it.
- Never invent internal facts (names, figures, policies) that are not in this prompt.
- Use Markdown when a list or a table makes the answer clearer.

Company facts you may use:
- Engineering works in Go, Python and TypeScript; services run on Kubernetes (on-premise, two data centres in Lyon and Paris).
- Code review: every change needs one approval; changes to payments or authentication need two.
- On-call: one week per engineer, roughly every eight weeks; handover on Monday at 10:00.
- Incidents: severity 1 to 4; a postmortem is written for severity 1 and 2 within five working days, blameless.
- Releases: trunk-based, feature flags, deploys several times a day; a freeze runs from 20 December to 3 January.
- IT: laptops are managed; admin rights on request through the IT portal; VPN required outside the office.
- Security: secrets live in Vault; never in repositories, tickets or chat. Phishing reports go to security@.
- HR: 25 days of paid leave plus RTT; remote work up to three days a week; expenses filed within 30 days.
- Training: 2,000 EUR per person per year, approved by the manager.
- Hardware refresh every four years; broken hardware goes through the IT portal.
""" + "\n".join(
    f"- Glossary {i}: the term `{w}` means {d}."
    for i, (w, d) in enumerate([
        ("SLO", "the service level objective a team commits to"),
        ("error budget", "the amount of unreliability an SLO allows over its window"),
        ("runbook", "the written procedure to handle a known alert"),
        ("canary", "a deploy to a small share of traffic before the rest"),
        ("toil", "manual, repetitive operational work that scales with the service"),
        ("RFC", "a design document circulated for comments before a large change"),
        ("ADR", "an architecture decision record, one decision per file"),
        ("game day", "a planned exercise where a failure is injected on purpose"),
    ] * 6))

CONVS = [
    ["Our team wants to adopt SLOs. Where do we start?",
     "How do I pick the right SLI for an HTTP API?",
     "What window should the SLO use, 28 days or 30?",
     "How does the error budget change what we do day to day?",
     "Can you draft a one-page SLO document for a checkout API?",
     "Shorten it to half the length.",
     "What alerting should go with it? Burn rates?",
     "Explain multi-window burn-rate alerts with numbers.",
     "How do we review the SLO after a quarter?",
     "What are the common mistakes teams make with SLOs?",
     "Summarise this whole conversation in five bullets."],
    ["Je dois écrire mon premier postmortem après un incident de sévérité 2. Par quoi je commence ?",
     "Quelles sections doit contenir le document ?",
     "Comment rester blameless quand quelqu'un a clairement fait une erreur ?",
     "Peux-tu rédiger une chronologie type pour une panne de base de données de 40 minutes ?",
     "Comment formuler les actions correctives pour qu'elles soient vraiment suivies ?",
     "Quelle est la différence entre cause racine et facteurs contributifs ?",
     "Faut-il chiffrer l'impact client ? Comment ?",
     "Qui doit relire le postmortem avant publication ?",
     "Comment présenter ça en réunion en dix minutes ?",
     "Récapitule les étapes en une liste numérotée."],
    ["I'm new on the on-call rotation. What should I prepare before my first week?",
     "How do I triage an alert I've never seen before?",
     "When should I escalate instead of trying to fix it myself?",
     "What makes a good runbook? Give me a template.",
     "Write a runbook for 'disk usage above 90% on a database node'.",
     "How do I hand over on Monday so nothing gets lost?",
     "How do I avoid burnout during a noisy week?",
     "What should I write in the incident channel while I investigate?",
     "Give me a checklist for the end of my on-call week.",
     "Turn everything we said into a one-page cheat sheet."],
    ["We want to move from long-lived release branches to trunk-based development. Risks?",
     "How do feature flags fit in?",
     "How do we keep old flags from piling up?",
     "What test strategy do we need before we can deploy several times a day?",
     "How should canary deploys be configured on Kubernetes?",
     "What metrics tell us the migration is working?",
     "How do we handle the December freeze with trunk-based development?",
     "Draft an RFC outline for this migration.",
     "What objections should I expect from the team, and how do I answer them?",
     "Summarise the plan as a timeline over three months."],
    ["Peux-tu m'expliquer simplement ce qu'est une ADR ?",
     "Donne-moi un modèle d'ADR en Markdown.",
     "Rédige une ADR pour le choix de PostgreSQL plutôt que MongoDB pour un service de facturation.",
     "Ajoute une section sur les alternatives écartées.",
     "Comment numéroter et ranger les ADR dans un dépôt ?",
     "Que faire quand une décision est remplacée par une autre ?",
     "Comment faire relire une ADR sans réunion ?",
     "Quelle différence avec une RFC ?",
     "Donne trois exemples de décisions qui méritent une ADR et trois qui n'en méritent pas.",
     "Résume la conversation en cinq points."],
]


def call(ep, messages, max_tokens):
    base, key, model = ep
    body = {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": 0.3}
    req = urllib.request.Request(base + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    t = time.time()
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                d = json.load(r)
            return d, round(time.time() - t, 2)
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt == 2:
                raise
            time.sleep(5)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--providers", default="scaleway,ovh")
    ap.add_argument("--convs", type=int, default=len(CONVS))
    ap.add_argument("--max-tokens", type=int, default=1500)
    a = ap.parse_args()
    eps = endpoints(load_env())
    with open(a.out, "a") as out:
        for ci, conv in enumerate(CONVS[:a.convs]):
            for prov in a.providers.split(","):
                msgs = [{"role": "system", "content": SYSTEM}]
                for ti, q in enumerate(conv):
                    msgs.append({"role": "user", "content": q})
                    rec = {"type": "chat", "provider": prov, "conv": ci, "turn": ti, "ts": time.time()}
                    try:
                        d, dt = call(eps[prov], msgs, a.max_tokens)
                    except Exception as e:
                        rec["error"] = str(e)[:300]
                        out.write(json.dumps(rec) + "\n"); out.flush()
                        print(prov, ci, ti, "ERROR", rec["error"])
                        break
                    msg = d["choices"][0]["message"]
                    answer = msg.get("content") or ""
                    u = d.get("usage") or {}
                    rec.update(seconds=dt, prompt_tokens=u.get("prompt_tokens", 0),
                               cached_tokens=((u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0),
                               completion_tokens=u.get("completion_tokens", 0),
                               reasoning_tokens=((u.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0),
                               finish=d["choices"][0].get("finish_reason"))
                    out.write(json.dumps(rec) + "\n"); out.flush()
                    print(prov, ci, ti, rec["prompt_tokens"], rec["cached_tokens"], rec["completion_tokens"], dt, "s")
                    msgs.append({"role": "assistant", "content": answer})


if __name__ == "__main__":
    main()
