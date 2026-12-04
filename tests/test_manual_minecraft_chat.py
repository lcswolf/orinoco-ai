"""Offline tests for explicit manual Minecraft Java status checks."""
import pytest

from orinoco.hosting import manual_minecraft


@pytest.mark.parametrize(
    ("message", "hostname", "port"),
    [
        ("Ping play.example.net", "play.example.net", 25565),
        ("Please ping play.example.net.", "play.example.net", 25565),
        ("Check play.example.net:25570", "play.example.net", 25570),
        ("Test play.example.net:25570", "play.example.net", 25570),
        ("Is 8.8.8.8 online?", "8.8.8.8", 25565),
        ("Ping 8.8.8.8:25570", "8.8.8.8", 25570),
        ("Check [2001:4860:4860::8888]:25565", "2001:4860:4860::8888", 25565),
    ],
)
def test_parse_manual_minecraft_targets(message, hostname, port):
    target = manual_minecraft.parse_manual_minecraft_target(message)
    assert target is not None
    assert (target.hostname, target.port) == (hostname, port)


def test_manual_parser_requires_explicit_status_intent():
    assert manual_minecraft.parse_manual_minecraft_target(
        "My server is play.example.net"
    ) is None


def test_manual_parser_rejects_ambiguous_multiple_targets():
    assert manual_minecraft.parse_manual_minecraft_target(
        "Ping play-one.example.net and play-two.example.net"
    ) is None


def test_manual_parser_rejects_invalid_port():
    with pytest.raises(ValueError, match="port"):
        manual_minecraft.parse_manual_minecraft_target("Ping play.example.net:65536")


@pytest.mark.anyio
async def test_manual_reference_does_not_query_when_feature_is_disabled(monkeypatch):
    class NeverCalled:
        async def query_manual(self, **kwargs):
            raise AssertionError("network client must not be called")

    monkeypatch.setattr(manual_minecraft, "_enabled", lambda: False)
    monkeypatch.setattr(manual_minecraft, "_CLIENT", NeverCalled())
    result = await manual_minecraft.build_manual_minecraft_reference(
        message="Ping play.example.net", authenticated_user_id=42
    )
    assert "disabled" in result


@pytest.mark.anyio
async def test_manual_reference_uses_authenticated_user_and_returns_verified_counts(monkeypatch):
    class FakeStatus:
        players_online = 3
        players_max = 20

    class FakeClient:
        def __init__(self):
            self.calls = []

        async def query_manual(self, **kwargs):
            self.calls.append(kwargs)
            return FakeStatus()

    client = FakeClient()
    monkeypatch.setattr(manual_minecraft, "_enabled", lambda: True)
    monkeypatch.setattr(manual_minecraft, "_CLIENT", client)
    result = await manual_minecraft.build_manual_minecraft_reference(
        message="Check play.example.net:25570", authenticated_user_id=42
    )
    assert client.calls == [{
        "authenticated_user_id": 42,
        "hostname": "play.example.net",
        "port": 25570,
    }]
    assert "online and responding" in result
    assert "players online 3 of 20" in result
    assert "not permission to manage" in result


@pytest.mark.anyio
async def test_manual_reference_does_not_treat_timeout_as_offline(monkeypatch):
    from orinoco.game_servers.minecraft_java import GameQueryTimeout

    class TimeoutClient:
        async def query_manual(self, **kwargs):
            raise GameQueryTimeout("internal detail")

    monkeypatch.setattr(manual_minecraft, "_enabled", lambda: True)
    monkeypatch.setattr(manual_minecraft, "_CLIENT", TimeoutClient())
    result = await manual_minecraft.build_manual_minecraft_reference(
        message="Ping play.example.net", authenticated_user_id=42
    )
    assert "timed out" in result
    assert "does not prove" in result



def test_manual_parser_does_not_treat_dotted_software_versions_as_ip_addresses():
    assert manual_minecraft.parse_manual_minecraft_target(
        "Is Minecraft Bedrock version 1.26.63.1 up to date?"
    ) is None
    assert manual_minecraft.parse_manual_minecraft_target(
        "Check Minecraft Bedrock version 1.26.63.1 status"
    ) is None
