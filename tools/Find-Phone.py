"""Resolve only the enrolled Android's TLS service on the private Wi-Fi interface."""
import hashlib
import socket
import sys
import time
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT / "discovery"))
from zeroconf import DNSIncoming, DNSOutgoing, DNSQuestion, DNSService  # noqa: E402

SUFFIX = "._adb-tls-connect._tcp.local."
HOME = IPv4Network("192.168.1.0/24")


def discover(local, candidates):
    expected = (ROOT / "phone.sha256").read_text().strip().replace("-", "").lower()
    query = DNSOutgoing(0, multicast=False)
    query.add_question(DNSQuestion(SUFFIX[1:], 12, 1))  # PTR, IN
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((local, 0))
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(local))
        for host in {"224.0.0.251", *candidates}:
            if host == "224.0.0.251" or IPv4Address(host) in HOME:
                sock.sendto(query.packets()[0], (host, 5353))
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            sock.settimeout(max(0.01, deadline - time.monotonic()))
            try:
                data, (host, port) = sock.recvfrom(8192)
            except TimeoutError:
                return
            if port != 5353 or IPv4Address(host) not in HOME:
                continue
            for record in DNSIncoming(data).answers():
                if not isinstance(record, DNSService) or not record.name.endswith(SUFFIX):
                    continue
                parts = record.name.removesuffix(SUFFIX).split("-")
                if len(parts) < 3 or parts[0] != "adb" or not 10000 <= record.port <= 65535:
                    continue
                if hashlib.sha256(parts[1].encode()).hexdigest() == expected:
                    return f"{host}:{record.port}"


if __name__ == "__main__":
    endpoint = discover(sys.argv[1], sys.argv[2:])
    if endpoint:
        print(endpoint)
