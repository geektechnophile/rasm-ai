"""Proves there is no way out. Exit code 0 = sealed, 1 = something got through."""
import socket, sys

TCP = [("1.1.1.1", 443), ("8.8.8.8", 53), ("9.9.9.9", 443), ("2606:4700:4700::1111", 443)]
NAMES = ["example.com", "github.com", "ollama.com", "huggingface.co", "telemetry.qdrant.io", "api.smith.langchain.com"]
QUERY = b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00\x07example\x03com\x00\x00\x01\x00\x01"


def tcp(addr):
    try:
        socket.create_connection(addr, 3).close()
        return True
    except OSError:
        return False


def udp_dns(server):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(3)
        try:
            s.sendto(QUERY, (server, 53))
            return bool(s.recv(512))
        except OSError:
            return False


def resolves(name):
    try:
        return bool(socket.getaddrinfo(name, 443))
    except OSError:
        return False


leaks = [f"tcp {a[0]}:{a[1]}" for a in TCP if tcp(a)]
leaks += [f"udp-dns {s}" for s in ("1.1.1.1", "8.8.8.8") if udp_dns(s)]
leaks += [f"dns {n}" for n in NAMES if resolves(n)]
print("SEALED" if not leaks else "LEAK: " + ", ".join(leaks))
sys.exit(bool(leaks))
