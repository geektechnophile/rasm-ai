"""Second line of defence behind the sealed network: this process refuses outside addresses and other programs."""
import ipaddress, sys

ALLOWED_HOSTS = {"localhost", "ollama", "qdrant", "brain", "agent", "voice", "memory", "sync"}
ALLOWED_NETS = [ipaddress.ip_network(n) for n in ("127.0.0.0/8", "::1/128", "172.30.0.0/24")]
NO_PROCESS = {"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "pty.spawn"}


class Blocked(PermissionError):
    def __init__(self, what):
        super().__init__(what)
        print(f"BLOCKED {what}", file=sys.stderr, flush=True)     # the 72-hour test looks for this line


def _ok(host):
    host = host.decode() if isinstance(host, bytes) else str(host)
    try:
        ip = ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        return host in ALLOWED_HOSTS
    return any(ip.version == n.version and ip in n for n in ALLOWED_NETS)


def _hook(event, args):
    if event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        addr = args[1]
        if isinstance(addr, tuple) and not _ok(addr[0]):
            raise Blocked(f"{event} -> {addr[0]}")
    elif event == "socket.getaddrinfo" and args[0] and not _ok(args[0]):
        raise Blocked(f"dns -> {args[0]}")
    elif event in NO_PROCESS:
        raise Blocked(event)


def install_network_guard():
    """Call first in every service. Python cannot remove an audit hook once it is added."""
    sys.addaudithook(_hook)
