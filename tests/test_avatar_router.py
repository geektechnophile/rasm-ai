"""The Jinx avatar router: events, the deadpool cap, and the WebSocket stream."""
import asyncio
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "services")]

from schemas.avatar_event import AvatarEvent           # noqa: E402
from avatar_router import MoodIn, event_from_mood, one_sentence, router   # noqa: E402


def test_event_contract():
    e = AvatarEvent(state="SPEAKING", expression="sly_smirk", persona="architect", intensity=0.7)
    assert e.audio_level == 0.0 and e.watch_summary == ""
    with pytest.raises(Exception):
        AvatarEvent(state="FLYING", expression="sly_smirk", intensity=0.5)      # the states are fixed
    with pytest.raises(Exception):
        AvatarEvent(state="IDLE", expression="sly_smirk", intensity=1.5)        # and so is the range
    with pytest.raises(Exception):
        AvatarEvent(state="IDLE", expression="sly_smirk", intensity=0.5, watch_summary="x" * 141)


def test_mood_maps_to_state_and_expression():
    assert event_from_mood(MoodIn(mood="excited", intensity=0.9)).state == "EXCITED"
    assert event_from_mood(MoodIn(mood="no such mood")).state == "IDLE"          # unknown falls back
    assert event_from_mood(MoodIn(mood="angry")).expression == "angry_soot"
    assert event_from_mood(MoodIn(state="WALKING")).state == "WALKING"           # exact state wins
    e = event_from_mood(MoodIn(mood="angry", persona="deadpool", intensity=1.0))
    assert e.expression == "manic_pink"                                          # the persona colors the face


def test_deadpool_watch_cap_is_one_sentence():
    long_line = "This died again. What a surprise. Ship it anyway. Now."
    e = event_from_mood(MoodIn(mood="speaking", persona="deadpool", watch_summary=long_line))
    assert e.watch_summary == "This died again."                                 # one sentence, in code
    assert len(event_from_mood(MoodIn(persona="deadpool", watch_summary="x" * 200)).watch_summary) <= 140
    assert one_sentence("Only one!") == "Only one!"


def test_watch_summary_falls_back_to_caption():
    e = event_from_mood(MoodIn(mood="calm", caption="building the report"))
    assert e.watch_summary == "building the report"


def test_router_broadcasts_and_keeps_last():
    class FakeWS:
        def __init__(self):
            self.sent = []

        async def send_text(self, text):
            self.sent.append(json.loads(text))

    async def run():
        a, b = FakeWS(), FakeWS()
        router.clients.add(a)
        router.clients.add(b)
        await router.publish(event_from_mood(MoodIn(mood="speaking", caption="hello")))
        assert [c["payload"]["state"] for c in a.sent] == ["SPEAKING"]
        assert [c["payload"]["state"] for c in b.sent] == ["SPEAKING"]
        assert router.last["caption"] == "hello"                                  # a reconnecting client resumes here
        router.leave(a)
        router.leave(b)

    asyncio.run(run())
