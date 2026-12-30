"""接收 Forza UDP 遥测并转发原始数据报。"""

from __future__ import annotations

import logging
import select
import socket

from .packet import (
    DASH_PACKET_SIZE,
    SLED_PACKET_SIZE,
    TelemetryFrame,
    parse_dash_packet,
    parse_sled_packet,
)

_LOGGER = logging.getLogger(__name__)
_PACKET_FORMATS = {
    "dash": (DASH_PACKET_SIZE, parse_dash_packet),
    "sled": (SLED_PACKET_SIZE, parse_sled_packet),
}


def parse_target(spec: str) -> tuple[str, int]:
    """解析 IPv4、主机名或带方括号的 IPv6 目标。"""
    host, separator, port_text = spec.strip().rpartition(":")
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
        try:
            socket.inet_pton(socket.AF_INET6, host.partition("%")[0])
        except OSError:
            raise ValueError(f"无效的 UDP 目标地址：{spec!r}") from None
    elif any(char in host for char in ":[]"):
        raise ValueError(f"无效的 UDP 目标地址：{spec!r}")
    if (not separator or not host or any(char.isspace() for char in host)
            or not port_text.isascii() or not port_text.isdecimal()):
        raise ValueError(f"无效的 UDP 目标地址：{spec!r}")
    port = int(port_text)
    if not 1 <= port <= 65535:
        raise ValueError(f"UDP 目标端口超出范围：{spec!r}")
    return host, port


_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost", "::ffff:127.0.0.1"}
_WILDCARD_HOSTS = {"", "0.0.0.0", "::"}


def _is_self_target(target_host: str, target_port: int,
                    ignore_port: int | None, ignore_host: str) -> bool:
    if ignore_port is None or target_port != ignore_port:
        return False
    t_host = target_host.strip().lower()
    i_host = ignore_host.strip().lower()
    if i_host in _WILDCARD_HOSTS or t_host == i_host:
        return True
    return t_host in _LOOPBACK_HOSTS and i_host in _LOOPBACK_HOSTS


class UDPForwarder:
    def __init__(self, targets: list[str] | None = None, enabled: bool = True,
                 ignore_port: int | None = None, ignore_host: str = ""):
        self._sockets: dict[int, socket.socket] = {}
        self._destinations: tuple[tuple[socket.socket, tuple], ...] = ()
        self.set_targets(targets or [], enabled, ignore_port=ignore_port, ignore_host=ignore_host)

    def set_targets(self, targets: list[str], enabled: bool = True,
                    ignore_port: int | None = None, ignore_host: str = "") -> None:
        destinations = []
        for spec in targets if enabled else ():
            try:
                host, port = parse_target(spec)
                if _is_self_target(host, port, ignore_port, ignore_host):
                    _LOGGER.warning("跳过自环 UDP 转发目标 %r", spec)
                    continue
                addresses = socket.getaddrinfo(host, port, type=socket.SOCK_DGRAM)
            except (ValueError, OSError):
                _LOGGER.warning("无法解析 UDP 转发目标 %r", spec)
                continue
            for family, _, _, _, address in addresses:
                try:
                    sock = self._sockets.get(family)
                    if sock is None:
                        sock = socket.socket(family, socket.SOCK_DGRAM)
                        try:
                            sock.setblocking(False)
                        except OSError:
                            sock.close()
                            raise
                        self._sockets[family] = sock
                except OSError:
                    continue
                destinations.append((sock, address))
                break
        self._destinations = tuple(destinations)

    def forward(self, data: bytes) -> None:
        for sock, address in self._destinations:
            try:
                sock.sendto(data, address)
            except OSError:
                continue

    def close(self) -> None:
        self._destinations = ()
        for sock in self._sockets.values():
            sock.close()
        self._sockets.clear()


class UDPListener:
    def __init__(
        self,
        host: str,
        port: int,
        timeout: float = 0.2,
        packet_format: str = "dash",
        forwarder: UDPForwarder | None = None,
    ):
        try:
            self._packet_size, self._parser = _PACKET_FORMATS[packet_format]
        except KeyError:
            raise ValueError(f"不支持的遥测数据包格式：{packet_format!r}") from None
        if timeout < 0:
            raise ValueError("UDP 超时不能为负数")

        self.timeout = timeout
        self.forwarder = forwarder
        self._warned_sizes: set[int] = set()
        self._closed = False
        self.sock = self._bind(host, port)
        self.port = self.sock.getsockname()[1]

    @staticmethod
    def _bind(host: str, port: int) -> socket.socket:
        ipv6_host = "::" if host in ("", "0.0.0.0") else host
        try:
            socket.inet_pton(socket.AF_INET, ipv6_host)
        except OSError:
            pass
        else:
            ipv6_host = f"::ffff:{ipv6_host}"

        ipv4_host = "0.0.0.0" if host == "::" else host
        for family, bind_host in ((socket.AF_INET6, ipv6_host), (socket.AF_INET, ipv4_host)):
            try:
                sock = socket.socket(family, socket.SOCK_DGRAM)
                try:
                    if family == socket.AF_INET6:
                        sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 262144)
                    sock.bind((bind_host, port))
                    sock.setblocking(False)
                    return sock
                except BaseException:
                    sock.close()
                    raise
            except OSError:
                if family == socket.AF_INET:
                    raise
        raise RuntimeError("无法绑定 UDP 监听地址")

    def __enter__(self) -> UDPListener:
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()

    def close(self) -> None:
        self._closed = True
        self.sock.close()

    def recv_latest(self) -> tuple[bytes | None, tuple | None]:
        if self._closed:
            return None, None
        try:
            ready, _, _ = select.select([self.sock], [], [], self.timeout)
        except (OSError, ValueError):
            if self._closed:
                return None, None
            raise
        if not ready:
            return None, None

        latest, sender = None, None
        while not self._closed:
            try:
                data, address = self.sock.recvfrom(65536)
            except (BlockingIOError, ConnectionResetError):
                break
            except OSError:
                if self._closed:
                    break
                raise
            if self.forwarder is not None:
                self.forwarder.forward(data)
            size = len(data)
            if size == self._packet_size:
                latest, sender = data, address
            elif size not in self._warned_sizes:
                self._warned_sizes.add(size)
                _LOGGER.warning("遥测数据包长度为 %d 字节，预期 %d 字节", size, self._packet_size)
        return latest, sender

    def parse_packet(self, pkt: bytes) -> TelemetryFrame:
        if len(pkt) != self._packet_size:
            raise ValueError(f"遥测数据包长度为 {len(pkt)} 字节，预期 {self._packet_size} 字节")
        return self._parser(pkt)

    def recv_frame(self) -> tuple[TelemetryFrame | None, tuple | None]:
        data, address = self.recv_latest()
        return (self.parse_packet(data), address) if data is not None else (None, None)
