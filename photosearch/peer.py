"""Who is calling? Searches are answered only for Open WebUI's own process.

The owner decided that only Open WebUI's "Photo search" model may search the photos: no Claude client, no script. A
key alone cannot enforce that, so for every search the service takes one snapshot of the system's TCP table (on
Windows no administrator rights are needed) and checks two things:
1. the process that owns the client end of the connection is the process listening on Open WebUI's port: the Pipe
   runs inside Open WebUI, so its requests come from that very process (a child process of it is refused);
2. when the stack recorded Open WebUI's pid (.run/pids/open_webui.pid, written by `stack.py up` and the tray), that
   listener is the recorded process or its child, with the recorded start time. This stops a stand-in that listens
   on port 3000 while Open WebUI is down. Scheduled-task mode writes no pid file; there only check 1 applies.
`stack.py photos selftest` checks that a search from another process is refused.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

FILETIME_EPOCH = 11644473600  # seconds between 1601-01-01 (Windows FILETIME) and 1970-01-01
LOOPBACK = {"127.0.0.1", "::1", "::ffff:127.0.0.1", "localhost"}


def read_pidfile(path: str | Path) -> tuple[int, str | None]:
    """(pid, start-time token) from a stack pid file: "pid / executable / start time"."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
        return int(lines[0].strip() or 0), (lines[2].strip() if len(lines) > 2 and lines[2].strip() else None)
    except (OSError, ValueError, IndexError):
        return 0, None


def epoch_from_token(token: str | None, boot_time: float | None = None) -> float | None:
    """The process start time a pid file records, as epoch seconds: a Windows FILETIME (100 ns since 1601), Linux
    /proc start ticks since boot, or the `ps -o lstart` text other systems give."""
    if not token:
        return None
    if token.isdigit():
        n = int(token)
        if n > 10**15:
            return n / 1e7 - FILETIME_EPOCH
        if boot_time is None:
            try:
                import psutil

                boot_time = psutil.boot_time()
            except Exception:  # noqa: BLE001
                return None
        return boot_time + n / os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else None
    try:
        return time.mktime(time.strptime(" ".join(token.split()), "%a %b %d %H:%M:%S %Y"))
    except ValueError:
        return None


def _same_host(a: str, b: str) -> bool:
    return a == b or (a in LOOPBACK and b in LOOPBACK)


def client_pid(client: tuple[str, int], server_port: int, connections) -> int | None:
    """Pid of the process whose socket is `client` and talks to our port."""
    for c in connections:
        laddr, raddr = getattr(c, "laddr", None), getattr(c, "raddr", None)
        if not laddr or not raddr or not getattr(c, "pid", None):
            continue
        if laddr[1] == client[1] and raddr[1] == server_port and _same_host(laddr[0], client[0]):
            return c.pid
    return None


def listeners(port: int, connections) -> set[int]:
    return {c.pid for c in connections if getattr(c, "status", "") == "LISTEN" and getattr(c, "laddr", None)
            and c.laddr[1] == port and getattr(c, "pid", None)}


def _chain(pid: int, process) -> list:
    proc = process(pid)
    return [proc, *proc.parents()]


def descends_from(pid: int, ancestors: set[int], process) -> bool:
    try:
        return any(p.pid in ancestors for p in _chain(pid, process))
    except Exception:  # noqa: BLE001 - ended or not inspectable: refuse
        return False


def is_recorded(pid: int, pidfile: str | Path, process, tolerance: float = 2.0) -> bool:
    """True when `pid` is the recorded Open WebUI process, or its child, with the recorded start time."""
    want_pid, token = read_pidfile(pidfile)
    want_start = epoch_from_token(token)
    if not want_pid or want_start is None:
        return False
    try:
        for p in _chain(pid, process):
            if p.pid == want_pid:
                return abs(p.create_time() - want_start) <= tolerance
    except Exception:  # noqa: BLE001
        return False
    return False


def check(client: tuple[str, int], server_port: int, owui_port: int, pidfile: str | Path | None,
          connections, process) -> tuple[bool, str]:
    pid = client_pid(client, server_port, connections)
    if pid is None:
        return False, "could not tell which process is calling"
    owners = listeners(owui_port, connections)
    if not owners:
        return False, "Open WebUI is not running"
    if pid not in owners:  # the Pipe runs inside the process that serves Open WebUI; its children do not count
        return False, "only Open WebUI's Photo search model may search"
    if pidfile and Path(pidfile).exists() and read_pidfile(pidfile)[0]:
        if not any(is_recorded(o, pidfile, process) for o in owners):
            return False, "the process on Open WebUI's port is not the Open WebUI the stack started"
    return True, "open-webui"


class PeerCheck:
    def __init__(self, server_port: int, owui_port: int, pidfile: str = "", enabled: bool = True):
        self.server_port, self.owui_port, self.pidfile, self.enabled = server_port, owui_port, pidfile, enabled

    def allowed(self, client: tuple[str, int]) -> tuple[bool, str]:
        if not self.enabled:
            return True, "caller check off (photo_search.peer_check: false)"
        import psutil

        try:
            conns = psutil.net_connections(kind="tcp")
        except Exception as e:  # noqa: BLE001 - fail closed
            return False, f"could not read the TCP table ({type(e).__name__})"
        return check(client, self.server_port, self.owui_port, self.pidfile or None, conns, psutil.Process)
