from orinoco.research.robots import robots_allows


def test_robots_disallow_and_allow_longest_match():
    rules = """User-agent: *
Disallow: /private
Allow: /private/public$
"""
    assert not robots_allows("https://docs.example/private/secret", rules)
    assert robots_allows("https://docs.example/private/public", rules)
    assert not robots_allows("https://docs.example/private/public/child", rules)


def test_robots_uses_specific_agent_group_over_wildcard():
    rules = """User-agent: *
Disallow: /all

User-agent: Orinoco
Allow: /all/public
"""
    assert robots_allows("https://docs.example/all/public", rules)
    assert robots_allows("https://docs.example/other", rules)


def test_robots_allow_wins_equal_length_tie_and_wildcard_path():
    rules = """User-agent: Orinoco
Disallow: /docs/*.zip$
Allow: /docs/public.zip$
"""
    assert robots_allows("https://docs.example/docs/public.zip", rules)
    assert not robots_allows("https://docs.example/docs/private.zip", rules)


def test_robots_unmatched_agent_or_empty_disallow_allows():
    assert robots_allows("https://docs.example/private", "User-agent: OtherBot\\nDisallow: /")
    assert robots_allows("https://docs.example/private", "User-agent: *\\nDisallow:")
