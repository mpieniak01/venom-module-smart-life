from __future__ import annotations

import asyncio
import hashlib
import json
import socket
import struct
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from pydantic import ValidationError

from venom_module_smart_home import xiaomi_lan

if TYPE_CHECKING:
    from pathlib import Path


_DEVICE = 0x33333333
_HOST = "192.168.10.11"
_TOKEN = bytes(range(16))
_TOKEN_FILE = "purifier.hex"
_STAMP = 0x12345678
_REQUEST = 314
_PROPERTIES = ((9, 1, 1848), (2, 1, True), (2, 4, 0), (9, 11, 5))
_HELLO_REQUEST = bytes.fromhex("21310020") + b"\xff" * 28


def _digest(data: bytes) -> bytes:
    return hashlib.md5(data, usedforsecurity=False).digest()


def _hello(peer: int = _DEVICE) -> bytes:
    return struct.pack(">HHIII16s", 0x2131, 32, 0, peer, _STAMP, bytes(16))


def _wire_packet(
    body: dict,
    *,
    peer: int = _DEVICE,
    token: bytes = _TOKEN,
) -> bytes:
    """Construct a MiIO fixture without using the client codec."""
    payload = json.dumps(body, separators=(",", ":")).encode("utf-8")
    pad_size = 16 - len(payload) % 16
    key = _digest(token)
    cipher = Cipher(algorithms.AES(key), modes.CBC(_digest(key + token))).encryptor()
    ciphertext = cipher.update(payload + bytes([pad_size]) * pad_size) + cipher.finalize()
    header = struct.pack(">HHIII", 0x2131, 32 + len(ciphertext), 0, peer, _STAMP)
    return header + _digest(header + token + ciphertext) + ciphertext


def _property_results() -> list[dict]:
    return [
        {"did": str(_DEVICE), "siid": siid, "piid": piid, "code": 0, "value": value}
        for siid, piid, value in _PROPERTIES
    ]


def _reply(**fields) -> dict:
    return {"id": _REQUEST, "result": _property_results(), **fields}


class DatagramPeer:
    def __init__(self) -> None:
        self.replies: list[bytes | OSError] = []
        self.sent: list[bytes] = []
        self.recv_sizes: list[int] = []
        self.connected: tuple[str, int] | None = None
        self.timeout: float | None = None
        self.opened = False
        self.closed = False

    def open(self, family: int, kind: int) -> DatagramPeer:
        assert (family, kind) == (socket.AF_INET, socket.SOCK_DGRAM)
        self.opened = True
        return self

    def __enter__(self) -> DatagramPeer:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.closed = True

    def settimeout(self, timeout: float) -> None:
        self.timeout = timeout

    def connect(self, address: tuple[str, int]) -> None:
        self.connected = address

    def send(self, packet: bytes) -> int:
        self.sent.append(packet)
        return len(packet)

    def recv(self, size: int) -> bytes:
        self.recv_sizes.append(size)
        packet = self.replies.pop(0)
        if isinstance(packet, OSError):
            raise packet
        return packet


@pytest.fixture
def peer(monkeypatch: pytest.MonkeyPatch) -> DatagramPeer:
    peer = DatagramPeer()
    fake_socket = SimpleNamespace(
        socket=peer.open,
        AF_INET=socket.AF_INET,
        SOCK_DGRAM=socket.SOCK_DGRAM,
    )
    monkeypatch.setattr(xiaomi_lan, "socket", fake_socket)
    monkeypatch.setattr(xiaomi_lan, "secrets", SimpleNamespace(randbelow=lambda _: _REQUEST - 1))
    return peer


@pytest.fixture
def config() -> xiaomi_lan.XiaomiLanConfig:
    return xiaomi_lan.XiaomiLanConfig(host=_HOST, xiaomi_id=_DEVICE, token_file=_TOKEN_FILE)


@pytest.fixture
def credentials(tmp_path: Path) -> Path:
    (tmp_path / _TOKEN_FILE).write_text(_TOKEN.hex() + "\n", encoding="ascii")
    return tmp_path


def test_reads_only_the_four_authenticated_properties(
    config: xiaomi_lan.XiaomiLanConfig,
    credentials: Path,
    peer: DatagramPeer,
) -> None:
    peer.replies = [_hello(), _wire_packet(_reply())]

    state = asyncio.run(xiaomi_lan.read_xiaomi(config, credentials))

    assert state.model_dump() == {"power": True, "mode": "auto", "level": 5, "rpm": 1848}
    assert peer.connected == (_HOST, 54321)
    assert peer.timeout == 1.5
    assert peer.closed
    assert peer.recv_sizes == [512, 2048]
    expected_request = {
        "id": _REQUEST,
        "method": "get_properties",
        "params": [
            {"did": str(_DEVICE), "siid": siid, "piid": piid} for siid, piid, _ in _PROPERTIES
        ],
    }
    assert peer.sent == [_HELLO_REQUEST, _wire_packet(expected_request)]


@pytest.mark.parametrize(
    ("replies", "error", "send_count"),
    [
        pytest.param([_hello(_DEVICE + 1)], "unexpected_device", 1, id="hello-peer"),
        pytest.param(
            [_hello(), _wire_packet(_reply(), peer=_DEVICE + 1)],
            "invalid_peer",
            2,
            id="response-peer",
        ),
        pytest.param(
            [_hello(), _wire_packet(_reply(), token=b"\xff" * 16)],
            "invalid_peer",
            2,
            id="wrong-key",
        ),
        pytest.param(
            [_hello(), _wire_packet(_reply(id=_REQUEST + 1))],
            "unmatched_response",
            2,
            id="request-id",
        ),
        pytest.param(
            [_hello(), TimeoutError("fixture")],
            "transport_unavailable",
            2,
            id="timeout",
        ),
        pytest.param(
            [_hello(), b"\x21\x31"],
            "transport_unavailable",
            2,
            id="truncated-header",
        ),
        pytest.param(
            [_hello(), _wire_packet(_reply()) + b"\0"],
            "invalid_packet",
            2,
            id="packet-length",
        ),
        pytest.param(
            [_hello(), _wire_packet(_reply(result={}))],
            "missing_readings",
            2,
            id="result-type",
        ),
        pytest.param(
            [_hello(), _wire_packet(_reply(result=_property_results()[1:]))],
            "unavailable_readings",
            2,
            id="missing-rpm",
        ),
        pytest.param(
            [
                _hello(),
                _wire_packet(
                    _reply(
                        result=[
                            {**prop, "value": 1}
                            if prop["siid"] == 2 and prop["piid"] == 1
                            else prop
                            for prop in _property_results()
                        ]
                    )
                ),
            ],
            "unavailable_readings",
            2,
            id="non-boolean-power",
        ),
    ],
)
def test_rejects_unavailable_or_invalid_measurements(
    config: xiaomi_lan.XiaomiLanConfig,
    credentials: Path,
    peer: DatagramPeer,
    replies: list[bytes | OSError],
    error: str,
    send_count: int,
) -> None:
    peer.replies = replies.copy()

    with pytest.raises(xiaomi_lan.LanUnavailable, match=rf"^{error}$"):
        asyncio.run(xiaomi_lan.read_xiaomi(config, credentials))

    assert len(peer.sent) == send_count
    assert peer.closed


@pytest.mark.parametrize(
    ("contents", "error"),
    [
        pytest.param(None, "missing_credentials", id="missing"),
        pytest.param("not-hex", "missing_credentials", id="not-hex"),
        pytest.param("aa", "invalid_credentials", id="wrong-length"),
    ],
)
def test_invalid_credentials_do_not_open_a_socket(
    config: xiaomi_lan.XiaomiLanConfig,
    tmp_path: Path,
    peer: DatagramPeer,
    contents: str | None,
    error: str,
) -> None:
    if contents is not None:
        (tmp_path / _TOKEN_FILE).write_text(contents, encoding="ascii")

    with pytest.raises(xiaomi_lan.LanUnavailable, match=rf"^{error}$"):
        asyncio.run(xiaomi_lan.read_xiaomi(config, tmp_path))

    assert not peer.opened


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("host", "8.8.8.8"),
        ("host", "127.0.0.1"),
        ("host", "172.32.0.1"),
        ("host", "169.254.1.1"),
        ("host", "fc00::1"),
        ("host", "purifier.local"),
        ("xiaomi_id", 0),
        ("xiaomi_id", 0x100000000),
        ("token_file", "../purifier.hex"),
        ("token_file", "/tmp/purifier.hex"),
        ("token_file", r"secrets\purifier.hex"),
    ],
)
def test_config_rejects_non_lan_destinations_and_unsafe_credentials(
    config: xiaomi_lan.XiaomiLanConfig,
    field: str,
    value: str | int,
) -> None:
    with pytest.raises(ValidationError) as error:
        xiaomi_lan.XiaomiLanConfig.model_validate({**config.model_dump(), field: value})

    assert error.value.errors()[0]["loc"] == (field,)
