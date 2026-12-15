"""Small, conservative robots.txt policy evaluator for public research crawling.

Supports user-agent groups, Allow/Disallow, '*' wildcards and '$' end anchors.
The longest matching rule wins; Allow wins ties. Empty Disallow rules are ignored.
"""
from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit
import re


@dataclass(frozen=True)
class _Rule:
    allow: bool
    pattern: str
    specificity: int
    regex: re.Pattern[str]


def _compile_pattern(value: str) -> _Rule | None:
    value = value.strip()
    if not value:
        return None
    anchored = value.endswith("$")
    body = value[:-1] if anchored else value
    escaped = "".join(".*" if char == "*" else re.escape(char) for char in body)
    expression = "^" + escaped + ("$" if anchored else "")
    try:
        compiled = re.compile(expression)
    except re.error:
        return None
    return _Rule(False, value, len(value.replace("*", "").replace("$", "")), compiled)


def robots_allows(url: str, robots_text: str, *, user_agent: str = "Orinoco") -> bool:
    """Return whether the URL path is allowed by the most specific applicable group.

    If no matching group/rule exists, allow. Callers must fail closed when robots.txt
    cannot be fetched or decoded, rather than treating an unavailable policy as empty.
    """
    parsed = urlsplit(url)
    target = parsed.path or "/"
    if parsed.query:
        target += "?" + parsed.query

    groups: list[tuple[list[str], list[tuple[bool, str]]]] = []
    agents: list[str] = []
    rules: list[tuple[bool, str]] = []
    saw_rule = False

    def finish() -> None:
        nonlocal agents, rules, saw_rule
        if agents:
            groups.append((agents, rules))
        agents, rules, saw_rule = [], [], False

    for raw_line in robots_text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        field, value = line.split(":", 1)
        field, value = field.strip().lower(), value.strip()
        if field == "user-agent":
            if saw_rule:
                finish()
            if not saw_rule:
                agents.append(value.lower())
        elif field in {"allow", "disallow"}:
            if agents:
                saw_rule = True
                rules.append((field == "allow", value))
    finish()

    agent = user_agent.lower()
    matching = []
    best_agent_len = -1
    for group_agents, group_rules in groups:
        specificity = max((len(token) for token in group_agents if token == "*" or token in agent), default=-1)
        if specificity > best_agent_len:
            best_agent_len = specificity
            matching = list(group_rules)
        elif specificity == best_agent_len and specificity >= 0:
            matching.extend(group_rules)
    if best_agent_len < 0:
        return True

    applicable: list[tuple[int, bool, _Rule]] = []
    for allow, value in matching:
        rule = _compile_pattern(value)
        if rule is None or not rule.regex.search(target):
            continue
        applicable.append((rule.specificity, allow, rule))
    if not applicable:
        return True
    longest = max(item[0] for item in applicable)
    return any(allow for length, allow, _ in applicable if length == longest)
