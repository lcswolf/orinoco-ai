from orinoco.research.robots import robots_allows


def test_disallow_prefix_blocks_matching_path():
    assert not robots_allows(
        "https://example.com/private/area",
        "User-agent: Orinoco\nDisallow: /private",
    )


def test_longer_allow_rule_overrides_disallow():
    assert robots_allows(
        "https://example.com/private/public/item",
        "User-agent: *\nDisallow: /private\nAllow: /private/public",
    )


def test_wildcard_and_end_anchor_are_respected():
    rules = "User-agent: Orinoco\nDisallow: /*.zip$"
    assert not robots_allows("https://example.com/files/archive.zip", rules)
    assert robots_allows("https://example.com/files/archive.zip/info", rules)


def test_unmatched_user_agent_group_does_not_apply():
    rules = "User-agent: OtherBot\nDisallow: /"
    assert robots_allows("https://example.com/", rules)


def test_empty_disallow_does_not_block_crawling():
    rules = "User-agent: *\nDisallow:"
    assert robots_allows("https://example.com/", rules)
