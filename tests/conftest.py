import json, os, sys, time
from pathlib import Path

import httpx, pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "services"), str(ROOT / "tests")]
os.environ.update(JARVIS_CONFIG=str(ROOT / "config/jarvis.yaml"), QDRANT_KEY="test-key")

from brain.api import create_app as brain_app                      # noqa: E402
from fakes import FakeOllama, FakeQdrant, Server, fake_embed       # noqa: E402
from memory.api import create_app as memory_app                    # noqa: E402
from memory.vault import Vault, device_for                         # noqa: E402


@pytest.fixture
def vault(tmp_path):
    """An open, empty, encrypted database. vault.key and vault.me are its key and this laptop."""
    v = Vault(tmp_path / "data")
    v.folder.mkdir()
    v.key, v.token = v.create("laptop")
    with v.tx() as db:
        v.me = device_for(db, v.token)
    yield v
    v.close()


@pytest.fixture
def ollama():
    fake = FakeOllama()
    server = Server(fake.app)
    fake.url = server.url
    yield fake
    server.stop()


@pytest.fixture
def qdrant():
    fake = FakeQdrant("test-key")
    server = Server(fake.app)
    fake.url = server.url
    yield fake
    server.stop()


class Stack:
    """The real memory and brain services, connected to a fake Ollama and a fake Qdrant."""
    def __init__(self, folder, ollama, qdrant):
        self.ollama, self.qdrant = ollama, qdrant
        self.memory_app = memory_app(data=folder, qdrant_url=qdrant.url, embed=fake_embed)
        self.memory = Server(self.memory_app)
        self.brain_app = brain_app(ollama.url, self.memory.url)
        self.brain = Server(self.brain_app)
        self.http = httpx.Client(timeout=20, trust_env=False)

    def unlock(self):
        r = self.http.post(f"{self.memory.url}/v1/memory/vault/unlock", json={"create": True}).json()
        self.key = r["key"]
        self.http.headers["Authorization"] = f"Bearer {r['token']}"
        return r

    def mem(self, method, path, body=None):
        return self.http.request(method, f"{self.memory.url}/v1/memory/{path}", json=body)

    def chat(self, text, **more):
        """Returns (status, list of lines). An error answer is one line."""
        with self.http.stream("POST", f"{self.brain.url}/v1/chat", json={"text": text, **more}) as r:
            if r.status_code != 200:
                r.read()
                return r.status_code, r.json()["error"]
            return 200, [json.loads(line) for line in r.iter_lines()]

    def llm(self, **body):
        return self.http.post(f"{self.brain.url}/internal/v1/llm", json={
            "messages": [{"role": "user", "content": "go"}], "priority": 2, **body})

    def settle(self):
        """Waits until every write has reached Qdrant."""
        index = self.memory_app.state.index
        wait_for(lambda: index.checked_at and not index.dirty and not index.lock.locked())

    def stop(self):
        self.http.close()
        self.brain.stop()
        self.memory.stop()


def wait_for(condition, seconds=10):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "waited too long"
        time.sleep(0.02)


@pytest.fixture
def locked_stack(tmp_path, ollama, qdrant):
    s = Stack(tmp_path, ollama, qdrant)
    yield s
    s.stop()


@pytest.fixture
def stack(locked_stack):
    locked_stack.unlock()
    return locked_stack
