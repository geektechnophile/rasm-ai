# Stand-ins for Ollama, Qdrant and Caddy, used only to run the stack where those images cannot be pulled.
# Never use this on the laptop: docker-compose.yml names the real images there.
FROM standin/python:3.11-slim-bookworm
RUN pip install --no-cache-dir starlette==1.11.2 uvicorn==0.58.0 caddy-bin
COPY tests/fakes.py /fakes.py
COPY tests/standins/server.py /server.py
