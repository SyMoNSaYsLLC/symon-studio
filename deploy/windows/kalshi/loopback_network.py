"""Confine the acceptance app's standard Python sockets and Windows asyncio outbound I/O."""
import sys
from asyncio.windows_events import IocpProactor


def check_host(host):
    if host not in ("127.0.0.1", b"127.0.0.1"):
        raise PermissionError("This acceptance session permits only numeric IPv4 loopback.")


def check_peer(address):
    if not isinstance(address, tuple) or not address:
        raise PermissionError("Only an IPv4 loopback address is permitted.")
    check_host(address[0])


def install_ipv4_loopback_policy():
    def inspect(event, args):
        if event in {"socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"} and args[0] is not None:
            check_host(args[0])
        elif event in {"socket.connect", "socket.sendto", "socket.sendmsg"} and args[-1] is not None:
            check_peer(args[-1])
    sys.addaudithook(inspect)
    # Windows asyncio uses overlapped Winsock operations instead of audited socket.connect/sendto.
    connect = IocpProactor.connect
    sendto = IocpProactor.sendto
    def local_connect(proactor, connection, address):
        check_peer(address)
        return connect(proactor, connection, address)
    def local_sendto(proactor, conn, buf, flags=0, addr=None):
        if addr is not None:
            check_peer(addr)
        return sendto(proactor, conn, buf, flags, addr)
    IocpProactor.connect = local_connect
    IocpProactor.sendto = local_sendto
