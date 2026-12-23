"""The second wall (the network guard), the secret scan, the shared error format, and the command line."""
import io, json, socket, subprocess, sys, time

import httpx, pytest

from common.contracts import flat_schema, quote_is_real
from common.errors import CODES, Fault, fault_from
from common.measure import report
from common.netguard import Blocked
from common.secretscan import scan
from common.util import clip, tokens, uuid7


# ---------- the secret scan ----------
def test_the_scan_is_clean_on_its_own_code(tmp_path):
    (tmp_path / "code.py").write_text("KEYS = 'sk-' + 'x' * 10\\nTOKEN = os.environ['QDRANT_KEY']")
    assert scan([str(tmp_path)], env={}) == []


def test_the_scan_finds_cloud_keys_and_banned_packages(tmp_path, monkeypatch):
    (tmp_path / "leak.txt").write_text("my key is sk-abc123def456ghi789jkl012mno and that is that")
    assert scan([str(tmp_path)], env={}) == [f"file {tmp_path / 'leak.txt'}"]
    assert scan([str(tmp_path / "nothing")], env={"OPENAI_API_KEY": "value", "HARMLESS": "x"}) == ["env OPENAI_API_KEY"]
    assert scan([str(tmp_path / "nothing")], env={"HOME_KEY": "sk-" + "z" * 30}) == ["env HOME_KEY"]
    monkeypatch.setattr("common.secretscan.distributions",
                        lambda: [type("D", (), {"metadata": {"Name": "openai"}})()])
    assert scan([], env={}) == ["package openai"]


# ---------- errors and helpers ----------
def test_every_error_has_its_place_and_keeps_its_words_out():
    fault = Fault("E_BUSY", "try again")
    assert fault.status == 503 and fault.retry and fault.body() == {"error": {"code": "E_BUSY", "message": "try again", "retry": True}}
    response = httpx.Response(422, json={"error": {"code": "E_VALIDATION", "message": "bad"}}, request=httpx.Request("GET", "http://memory/x"))
    assert fault_from(response).code == "E_VALIDATION"
    response = httpx.Response(500, text="oops", request=httpx.Request("GET", "http://memory/x"))
    assert fault_from(response).code == "E_INTERNAL"
    assert set(CODES) >= {"E_LOCKED", "E_AUTH", "E_VALIDATION", "E_TOO_LARGE", "E_BUSY", "E_MODEL", "E_BLOCKED",
                          "E_NOT_FOUND", "E_NOT_BUILT", "E_DAMAGED", "E_INTERNAL"}


def test_tokens_clip_and_ids():
    assert 7 <= tokens("one two three four five six seven") <= 12
    assert clip("one two three four five six seven eight", 6).endswith("…") and tokens(clip("x " * 200, 30)) <= 33
    first = uuid7()
    time.sleep(0.005)
    assert first < uuid7()                                  # ids sort by time


def test_structured_schemas_and_quotes():
    from common.contracts import SeedCard
    schema = flat_schema(SeedCard)
    assert "$ref" not in json.dumps(schema) and schema["properties"]["tags"]["maxItems"] == 3
    assert quote_is_real("the invoice app", "I said the invoice app today")
    assert not quote_is_real("the invoice app", "something else entirely")
    assert not quote_is_real("hi", "hi")                    # too short to trust


# ---------- the command line ----------
@pytest.fixture
def cli():
    from common.client import Client
    made = {"calls": [], "replies": []}

    def handler(request):
        made["calls"].append((request.method, request.url.path, json.loads(request.read() or b"null")))
        reply = made["replies"].pop(0)
        body = ("\n".join(json.dumps(line) for line in reply["lines"]) + "\n") if "lines" in reply \
            else json.dumps(reply.get("json", reply))
        return httpx.Response(200, content=body.encode(), request=request,
                              headers={"content-type": "application/x-ndjson"})

    client = Client.__new__(Client)
    client.session, client.http = None, httpx.Client(transport=httpx.MockTransport(handler), base_url="http://x",
                                                     headers={"Authorization": "Bearer t"}, trust_env=False)
    return client, made


def test_client_answers_streams_and_saves(cli, capsys):
    client, made = cli
    made["replies"] = [{"lines": [{"type": "start", "session_id": "s1"}, {"type": "text", "text": "Hello "},
                                  {"type": "text", "text": "there."},
                                  {"type": "end", "response": {"text": "Hello there."}, "stats": {"finished": True}}]}]
    client.say("hi")
    assert capsys.readouterr().out == "Hello there.\n" and client.session == "s1"
    made["replies"] = [{"lines": [{"type": "start", "session_id": "s1"},
                                  {"type": "error", "error": {"code": "E_MODEL", "message": "no"}}]}]
    with pytest.raises(Fault, match="E_MODEL"):
        list(client.stream("hi"))
    made["replies"] = [{"json": {"id": "i1"}}]
    client.do("idea", "a new one")
    assert made["calls"][-1][2]["text"] == "a new one" and capsys.readouterr().out == "Saved.\n"


def test_client_vault_prints_plain_lines_for_the_scripts(cli, capsys):
    client, made = cli
    made["replies"] = [{"json": {"exists": False, "unlocked": False}}]
    client.vault("state")
    assert capsys.readouterr().out == "new\n"
    made["replies"] = [{"json": {"unlocked": True, "key": "k" * 64, "recovery_code": "CODE-CODE-CODE", "token": "tok"}}]
    client.vault("create")
    assert capsys.readouterr().out.split() == ["k" * 64, "CODE-CODE-CODE", "tok"]


def test_client_forgets_by_code_and_refuses_ambiguity(cli, capsys):
    client, made = cli
    made["replies"] = [{"json": [{"id": "a-1111"}, {"id": "b-1111"}]}]
    with pytest.raises(Fault, match="2 ideas have the code"):
        client.forget("1111")
    made["replies"] = [{"json": [{"id": "a-1111"}, {"id": "b-2222"}]}, {"json": {"forgotten": 1}}]
    client.forget("1111")
    assert capsys.readouterr().out.startswith("Forgotten.")


def test_measure_report_counts_and_advises():
    stats = [{"search_ms": 40, "prompt_tokens": 1500, "prompt_speed": 900, "answer_speed": 40, "memory_complete": True}
             for _ in range(100)]
    text, passed = report([2.0] * 100, stats, [{"name": "qwen3.5-text:9b", "size": 6e9, "size_vram": 6e9}], 2600)
    assert passed and "100 of 100 prompts" in text
    text, passed = report([2.0] * 90 + [4.0] * 10, stats, [{"name": "qwen3.5-text:9b", "size": 6e9, "size_vram": 3e9}], 2600)
    assert not passed and "**FAIL**" in text and "fast_prompt_tokens" in text
    text, passed = report([1.0] * 100, [dict(s, memory_complete=False) for s in stats], None, 2600)
    assert not passed and "Qdrant" in text
