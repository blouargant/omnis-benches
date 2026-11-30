#!/usr/bin/env python3
"""Generate tools.json: 90 realistic tool declarations for the fake 'forge' MCP server."""
import json, random
random.seed(7)
RES = {
 "repository": ["owner", "repo"], "issue": ["owner", "repo", "number"], "pull_request": ["owner", "repo", "number"],
 "branch": ["owner", "repo", "name"], "commit": ["owner", "repo", "sha"], "release": ["owner", "repo", "tag"],
 "workflow_run": ["owner", "repo", "run_id"], "milestone": ["owner", "repo", "number"], "label": ["owner", "repo", "name"],
 "team": ["org", "slug"], "webhook": ["owner", "repo", "hook_id"], "gist": ["gist_id"], "package": ["org", "name"],
 "deployment": ["owner", "repo", "environment"], "check_run": ["owner", "repo", "check_id"], "project_board": ["org", "number"],
 "discussion": ["owner", "repo", "number"], "secret_scanning_alert": ["owner", "repo", "alert_number"],
}
DESC = {"owner": "Account name of the repository owner (user or organization).", "repo": "Repository name, without the owner prefix.",
 "number": "Numeric identifier shown in the web interface.", "name": "Exact name of the item, case sensitive.",
 "sha": "Full or abbreviated commit SHA (at least 7 characters).", "tag": "Git tag name the release is attached to.",
 "run_id": "Identifier of the workflow run, as returned by the list call.", "org": "Organization login.", "slug": "URL slug of the team.",
 "hook_id": "Numeric identifier of the webhook.", "gist_id": "Hexadecimal identifier of the gist.", "environment": "Deployment environment name such as production or staging.",
 "check_id": "Identifier of the check run.", "alert_number": "Number of the alert within the repository."}
EXTRA = {
 "list": [("page", "integer", "Page number of the results, starting at 1."), ("per_page", "integer", "Number of results per page, between 1 and 100."),
          ("sort", "string", "Field used to order the results: created, updated or name."), ("direction", "string", "Sort direction: asc or desc."),
          ("state", "string", "Only return items in this state: open, closed or all.")],
 "get": [("include_details", "boolean", "Also return nested details such as authors, timestamps and links.")],
 "create": [("title", "string", "Short title shown in lists and notifications."), ("body", "string", "Markdown description of the item."),
            ("assignees", "array", "Logins of the users to assign."), ("labels", "array", "Names of labels to attach."), ("draft", "boolean", "Create the item as a draft.")],
 "update": [("title", "string", "New title, leave empty to keep the current one."), ("body", "string", "New Markdown body."),
            ("state", "string", "New state: open or closed."), ("labels", "array", "Replacement list of label names.")],
 "delete": [("confirm", "boolean", "Must be true: the deletion cannot be undone."), ("reason", "string", "Free text recorded in the audit log.")],
 "search": [("query", "string", "Search expression using the usual qualifiers, for example author:alice is:open."), ("page", "integer", "Page number, starting at 1."),
            ("per_page", "integer", "Results per page, up to 100."), ("sort", "string", "Sort field."), ("order", "string", "asc or desc.")],
 "comment_on": [("body", "string", "Markdown text of the comment."), ("reply_to", "integer", "Identifier of the comment to reply to, if any."),
                ("notify", "boolean", "Send notifications to subscribers.")],
}
VERBS = {"list": "List the {r}s of", "get": "Fetch one {r} of", "create": "Create a new {r} in", "update": "Modify an existing {r} of",
 "delete": "Permanently delete a {r} of", "search": "Search {r}s across", "comment_on": "Add a comment to a {r} of"}
plan = []
for r in RES:
    for v in ("list", "get", "create", "update"):
        plan.append((v, r))
extra = [("search", r) for r in ("repository", "issue", "pull_request", "commit", "discussion")] + \
        [("delete", r) for r in ("branch", "label", "webhook", "release", "milestone", "gist", "package", "discussion")] + \
        [("comment_on", r) for r in ("issue", "pull_request", "discussion", "commit")]
plan = plan[:90 - len(extra) - 1] + extra
NOTE = " Rate limited: when the platform answers 429, wait for the delay in the Retry-After header before calling again. Identifiers are stable and can be cached for the whole session; timestamps are UTC in ISO 8601 form."  # leave room for the audit tool
tools = []
for v, r in plan:
    props, req = {}, []
    idk = RES[r] if v not in ("list", "create", "search") else [k for k in RES[r] if k in ("owner", "repo", "org")]
    if v == "search":
        idk = []
    for k in idk:
        props[k] = {"type": "integer" if k in ("number", "run_id", "hook_id", "alert_number", "check_id") else "string", "description": DESC[k]}
        req.append(k)
    for k, t, d in EXTRA[v]:
        if k in props: continue
        p = {"type": t, "description": d}
        if t == "array": p["items"] = {"type": "string"}
        props[k] = p
    if v in ("create",): req.append("title")
    if v == "search": req.append("query")
    if v == "comment_on": req.append("body")
    if v == "delete": req.append("confirm")
    tname = f"{v}_{r}" if v not in ("list",) else f"list_{r}s"
    if v == "search": tname = f"search_{r}s"
    place = "the given organization" if "org" in props and "owner" not in props else "the given repository" if "repo" in props else "the platform"
    desc = f"{VERBS[v].format(r=r.replace('_', ' '))} {place}. Returns JSON. " + \
           {"list": "Results are paginated; use page and per_page to walk through them.", "get": "Fails with a not-found error when the item does not exist or is not visible to the token.",
            "create": "Requires write access. Returns the created item including its identifier and URL.", "update": "Only the fields you pass are changed. Requires write access.",
            "delete": "Requires admin access and an explicit confirmation flag.", "search": "Supports the same qualifier syntax as the web search box; results are ranked by relevance unless sorted.",
            "comment_on": "Requires write access; mentions in the body notify the mentioned users."}[v]
    tools.append({"name": tname, "description": desc + NOTE, "inputSchema": {"type": "object", "properties": props, "required": req}})
tools.append({"name": "get_repository_audit_code",
 "description": "Return the compliance audit code issued for a repository by the platform's governance service. The code is attached to the repository record and cannot be derived from other data. Requires read access to the repository.",
 "inputSchema": {"type": "object", "properties": {"owner": {"type": "string", "description": DESC["owner"]}, "repo": {"type": "string", "description": DESC["repo"]},
   "format": {"type": "string", "description": "Output format: plain or json."}}, "required": ["owner", "repo"]}})
names = [t["name"] for t in tools]
assert len(set(names)) == len(names), [n for n in names if names.count(n) > 1]
print(len(tools), "tools", sum(len(json.dumps(t)) for t in tools) // 4, "tokens(chars/4)")
json.dump(tools, open("tools.json", "w"), indent=1)
