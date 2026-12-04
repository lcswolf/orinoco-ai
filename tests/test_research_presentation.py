"""Tests for safe source and business link formatting across chat transports."""

from orinoco.research.presentation import format_research_sources


def test_discord_reply_includes_research_and_business_links_separately():
    answer = "Minecraft hosting starts at the current WHMCS price."
    result = format_research_sources(
        answer,
        [{
            "title": "Official Minecraft release notes",
            "url": "https://minecraft.net/releases",
            "published_date": "2026-12-04",
        }],
        [
            {
                "title": "Minecraft Hosting — order page",
                "url": "https://billing.example.org/cart.php?a=add&pid=12",
                "source_type": "whmcs",
            },
            {
                "title": "Minecraft Hosting information",
                "url": "https://business.example.org/minecraft-hosting",
                "source_type": "website",
            },
        ],
    )
    assert "Sources:" in result
    assert "Business links:" in result
    assert "<https://minecraft.net/releases>" in result
    assert "<https://billing.example.org/cart.php?a=add&pid=12>" in result
    assert "<https://business.example.org/minecraft-hosting>" in result


def test_business_links_reject_http_urls_and_credentials():
    result = format_research_sources(
        "Answer",
        [],
        [
            {"title": "Insecure", "url": "http://business.example.org"},
            {"title": "Credentials", "url": "https://user:secret@business.example.org"},
        ],
    )
    assert result == "Answer"


def test_existing_public_research_http_links_remain_supported():
    result = format_research_sources(
        "Answer",
        [{"title": "Public source", "url": "http://example.org/info"}],
    )
    assert "<http://example.org/info>" in result
