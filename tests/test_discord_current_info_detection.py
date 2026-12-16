from orinoco.discord.server_manager import is_current_information_request


def test_current_information_request_detects_freshness_terms():
    for message in (
        "What is the latest Minecraft version?",
        "What are the newest Paper features?",
        "Is this the current release?",
        "Show recent Bedrock changes",
        "Is this version up to date?",
    ):
        assert is_current_information_request(message)


def test_current_information_request_ignores_unrelated_support_questions():
    for message in (
        "How do I whitelist a player?",
        "My server keeps crashing",
        "How do I change the MOTD?",
    ):
        assert not is_current_information_request(message)
