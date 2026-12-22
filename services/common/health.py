"""Container health check. A locked database counts as healthy: it only waits for its key."""
import sys, urllib.request

try:
    ok = urllib.request.urlopen("http://127.0.0.1:8000/healthz", timeout=2).status == 200
except OSError:
    ok = False
sys.exit(not ok)
