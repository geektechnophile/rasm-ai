"""Stand-ins for Ollama and Qdrant, for this sandbox only. On the laptop, docker-compose.yml uses the real ones.

Run as:  python server.py ollama   or   python server.py qdrant
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fakes import FakeOllama, FakeQdrant  # noqa: E402

import uvicorn  # noqa: E402

if sys.argv[1] == "ollama":
    app, port = FakeOllama(smart=True).app, 11434
else:
    app, port = FakeQdrant(os.environ.get("QDRANT__SERVICE__API_KEY", "")).app, 6333
uvicorn.run(app, host="0.0.0.0", port=port, log_level="warning")
