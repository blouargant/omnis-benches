"""GEPA proposal step with guards: a proposal that drops a protected rule, names
a scenario, grows too much, or is empty/unchanged/unfenced is refused and asked
again; after three refusals the parent text is kept."""
import json
import re
import time
from pathlib import Path

from gepa.strategies.instruction_proposal import InstructionProposalSignature

from . import guards

ATTEMPTS = 3

# GEPA's default template, minus its advice to copy "niche and domain specific
# factual information" from the examples into the instruction — that is how a
# prompt learns the bench — plus the three rules the guards enforce.
REFLECTION_TEMPLATE = """I provided an AI agent with the following text, part of its system instructions:
```
<curr_param>
```

Below are tasks the agent was given, what it did, and feedback on what went wrong:
```
<side_info>
```

Write an improved version of the text so the agent behaves better on tasks like these.
- Find the general behaviour behind each failure and fix that behaviour; do not describe these particular tasks.
- Never mention names of hosts, services, files, people or values that appear in the examples, nor their expected answers.
- Keep every rule of the current text unless the feedback shows it is wrong; reword freely.
- Stay concise: the text is sent to the model on every call. Do not make it much longer than it is.

Provide the new text within ``` blocks."""


RULE_TEMPLATE = """I provided an AI agent with the following text, part of its system instructions:
```
<curr_param>
```

Below are tasks the agent was given, what it did, and feedback on what went wrong:
```
<side_info>
```

Make exactly ONE change to the text, as one operation, and nothing else. Reply with the operation alone inside a ``` block, in one of these forms:
ADD: <one new rule>
NARROW: <an existing sentence, copied exactly> => <that sentence, narrowed or corrected>
REMOVE: <an existing sentence, copied exactly>
- A rule is one sentence that states its condition and the failure it guards against.
- Find the general behaviour behind the failures; never mention names of hosts, services, files, people or values from the examples, nor their expected answers.
- Do not remove a rule unless the feedback shows it is wrong."""

RULE_GROWTH = 400


def apply_rule_op(text, op):
    """Apply one ADD / NARROW / REMOVE operation to `text`. NARROW and REMOVE
    must name an existing unit (see guards.unit_spans) exactly, after whitespace
    normalisation. Raises ValueError with a reason the model can act on."""
    op = op.strip()
    m = re.match(r"(ADD|NARROW|REMOVE):\s*(.*)\Z", op, re.S)
    if not m or not m.group(2).strip():
        raise ValueError("the operation must start with ADD:, NARROW: or REMOVE: followed by text")
    kind, arg = m.group(1), m.group(2).strip()
    if kind == "ADD":
        if len(guards.units(arg)) != 1:
            raise ValueError("ADD must be exactly one sentence")
        body = text.rstrip("\n")
        tail = text[len(body):]
        return body + ("\n" if body else "") + arg + (tail or "")
    old, new = arg, None
    if kind == "NARROW":
        if "=>" not in arg:
            raise ValueError("NARROW needs '<old sentence> => <new sentence>'")
        old, new = (s.strip() for s in arg.split("=>", 1))
        if not new:
            raise ValueError("NARROW has an empty new sentence")
        new = guards._BLOCK.sub("", new, count=1).strip()
        if len(guards.units(new)) != 1:
            raise ValueError("NARROW's new text must be exactly one sentence")
    old = guards._BLOCK.sub("", old, count=1)     # the list marker is not part of a sentence
    target = guards.norm_space(old)
    for a, b, g0, g1, whole in guards.unit_details(text):
        if guards.norm_space(text[a:b]) != target:
            continue
        if new is not None:
            return text[:a] + new + text[b:]
        if whole:    # the item's only sentence: drop the whole item/line
            end = g1
            if end < len(text) and text[end:end + 1] == "\r":
                end += 1
            if text[end:end + 1] == "\n":
                end += 1
            start = text.rfind("\n", 0, g0) + 1
            return text[:start] + text[end:]
        end = b
        while end < len(text) and text[end] in " \t\n":
            end += 1
        return text[:a] + text[end:]
    raise ValueError(f"the sentence to {kind.lower()} is not in the current text "
                     f"(it must be exactly one sentence): {old[:120]!r}")


class GuardedProposer:
    def __init__(self, reflection, keep_check, seeds, deny, keep, reach, log, mode="rewrite"):
        self.mode = mode
        self.reflection, self.keep_check = reflection, keep_check
        self.seeds, self.deny, self.keep, self.reach = seeds, deny, keep, reach
        self.log = Path(log)
        self.log.parent.mkdir(parents=True, exist_ok=True)

    def _note(self, **kw):
        with self.log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": round(time.time(), 1), **kw}, ensure_ascii=False) + "\n")

    def _reject_reason(self, name, raw, text, candidate):
        if "```" not in raw:
            return "the reply had no ``` block"
        if not text.strip():
            return "the proposed text is empty"
        if text.strip() == candidate[name].strip():
            return "the proposed text is identical to the current one"
        hits = guards.leaks(text, self.deny)
        if hits:
            return "it names scenario details: " + ", ".join(hits[:10])
        if self.mode == "rule":
            limit = len(candidate[name]) + RULE_GROWTH
            if len(text) > limit:
                return f"it is too long ({len(text)} characters; the limit is {limit})"
            many = guards.one_rule(candidate[name], text)
            if many:
                return many
        elif guards.too_long(text, self.seeds[name]):
            return (f"it is too long ({len(text)} characters; the limit is "
                    f"{int(1.3 * len(self.seeds[name]))})")
        trial = dict(candidate, **{name: text})
        sharing = [k for k in trial if self.reach.get(k, set()) & self.reach.get(name, set())]
        scope = {k: trial[k] for k in sharing}
        # Every rule of every component the same agents read: a rule may move
        # between them, but must not be lost from all of them.
        rules = [r for k in sharing for r in self.keep.get(k, [])]
        dropped = guards.dropped_rules(scope, rules, self.keep_check)
        if dropped:
            return "it no longer states these rules: " + " | ".join(dropped)
        return None

    def __call__(self, candidate, reflective_dataset, components_to_update):
        out = {}
        for name in components_to_update:
            records = list(reflective_dataset.get(name, []))
            reason = None
            for attempt in range(1, ATTEMPTS + 1):
                template = RULE_TEMPLATE if self.mode == "rule" else REFLECTION_TEMPLATE
                if reason:
                    template += f"\n\nYour previous proposal was refused because {reason}. Fix that."
                prompt = InstructionProposalSignature.prompt_renderer({
                    "current_instruction_doc": candidate[name],
                    "dataset_with_feedback": records, "prompt_template": template})
                raw = self.reflection(prompt)
                text = InstructionProposalSignature.output_extractor(raw)["new_instruction"]
                reason = None
                if self.mode == "rule":
                    if "```" in raw:
                        try:
                            text = apply_rule_op(candidate[name], text)
                        except ValueError as e:
                            reason = str(e)
                elif self.seeds[name].endswith("\n") and text and not text.endswith("\n"):
                    # GEPA's extractor strips the text; keep the seed's final newline.
                    text += "\n"
                if reason is None:
                    reason = self._reject_reason(name, raw, text, candidate)
                self._note(component=name, attempt=attempt,
                           verdict="accepted" if reason is None else "rejected",
                           reason=reason, text=text)
                if reason is None:
                    out[name] = text
                    break
            else:
                out[name] = candidate[name]
        return out
