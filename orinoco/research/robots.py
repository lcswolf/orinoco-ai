"""Small, conservative robots.txt path evaluator for trusted-source crawling."""

from __future__ import annotations

from urllib.parse import urlsplit


def robots_allows(url: str, robots_text: str, user_agent: str = "Orinoco") -> bool:
    """Return whether robots.txt permits this URL for the Orinoco crawler.

    The parser supports user-agent groups, Allow/Disallow path prefixes and
    '*' wildcards. It deliberately fails open only when no applicable rules
    exist; callers must separately enforce same-origin and URL safety.
    """
    try:
        path = urlsplit(url).path or "/"
        if urlsplit(url).query:
            path += "?" + urlsplit(url).query
    except ValueError:
        return False

    groups: list[tuple[list[str], list[tuple[str, str]]]] = []
    agents: list[str] = []
    rules: list[tuple[str, str]] = []
    saw_rule = False

    def flush() -> None:
        nonlocal agents, rules, saw_rule
        if agents:
            groups.append((agents, rules))
        agents, rules, saw_rule = [], [], False

    for raw_line in robots_text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, value = (part.strip() for part in line.split(":", 1))
        key = key.casefold()
        if key == "user-agent":
            if saw_rule:
                flush()
            agents.append(value.casefold())
        elif key in {"allow", "disallow"} and agents:
            saw_rule = True
            if value:
                rules.append((key, value))

    flush()
    agent = user_agent.casefold()
    applicable: list[tuple[str, str]] = []
    matching_groups = [
        group_rules for group_agents, group_rules in groups
        if any(token == "*" or token in agent for token in group_agents)
    ]
    if matching_groups:
        for group_rules in matching_groups:
            applicable.extend(group_rules)

    if not applicable:
        return True

    import re

    matches: list[tuple[int, str]] = []
    for directive, pattern in applicable:
        expression = "^" + re.escape(pattern).replace(r"\\*", ".*")
        if pattern.endswith("$"):
            expression = expression[:-2] + "$"
        else:
            expression += ".*"
        if re.match(expression, path):
            matches.append((len(pattern.rstrip("$")), directive))

    if not matches:
        return True
    longest = max(length for length, _directive in matches)
    # RFC 9309: equally specific Allow and Disallow rules prefer Allow.
    return any(directive == "allow" for length, directive in matches if length == longest)
