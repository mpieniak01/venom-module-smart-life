"""Authenticated read-only MiIO transport for the Xiaomi 4 Compact."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import json
import secrets
import socket
import struct
from pathlib import Path
from typing import Annotated

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .automation_models import PurifierState

_MAGIC = 0x2131
_HELLO = bytes.fromhex("21310020") + b"\xff" * 28
_HEADER = struct.Struct(">HHIII16s")
_PROPERTIES = ((9, 1), (2, 1), (2, 4), (9, 11))


class LanUnavailable(RuntimeError):
    """The configured peer did not return valid, current measurements."""


class XiaomiLanConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    host: str
    xiaomi_id: Annotated[int, Field(strict=True, gt=0, le=0xFFFFFFFF)]
    token_file: Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,80}$")]

    @field_validator("host")
    @classmethod
    def validate_host(cls, value: str) -> str:
        address = ipaddress.IPv4Address(value)
        if not any(address in ipaddress.IPv4Network(network) for network in (
            "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
        )):
            raise ValueError("A private LAN address is required")
        return str(address)


def _md5(data: bytes) -> bytes:
    # MiIO fixes both the key derivation and the packet digest to MD5.
    return hashlib.md5(data, usedforsecurity=False).digest()


def _cipher(token: bytes) -> Cipher:
    key = _md5(token)
    return Cipher(algorithms.AES128(key), modes.CBC(_md5(key + token)))


def _encode(body: dict, device_id: int, timestamp: int, token: bytes) -> bytes:
    pad = padding.PKCS7(128).padder()
    padded = pad.update(json.dumps(body, separators=(",", ":")).encode()) + pad.finalize()
    encrypt = _cipher(token).encryptor()
    data = encrypt.update(padded) + encrypt.finalize()
    header = _HEADER.pack(_MAGIC, _HEADER.size + len(data), 0, device_id, timestamp, token)
    return header[:16] + _md5(header + data) + data


def _header(packet: bytes) -> tuple[int, int, bytes]:
    magic, length, _, device_id, seconds, proof = _HEADER.unpack_from(packet)
    if magic != _MAGIC or length != len(packet):
        raise LanUnavailable("invalid_packet")
    return device_id, seconds, proof


def _decode(packet: bytes, device_id: int, request_id: int, token: bytes) -> dict:
    peer, _, proof = _header(packet)
    payload = packet[_HEADER.size:]
    if peer != device_id or not hmac.compare_digest(proof, _md5(packet[:16] + token + payload)):
        raise LanUnavailable("invalid_peer")
    decrypt = _cipher(token).decryptor()
    padded = decrypt.update(payload) + decrypt.finalize()
    unpad = padding.PKCS7(128).unpadder()
    data = json.loads((unpad.update(padded) + unpad.finalize()).rstrip(b"\0"))
    if not isinstance(data, dict) or type(data.get("id")) is not int or data["id"] != request_id:
        raise LanUnavailable("unmatched_response")
    return data


def _properties(response: dict, device_id: int) -> PurifierState:
    results = response.get("result")
    if not isinstance(results, list):
        raise LanUnavailable("missing_readings")
    values = {}
    for prop in results:
        if not isinstance(prop, dict) or str(prop.get("did")) != str(device_id):
            continue
        service, property_id, code = (prop.get(key) for key in ("siid", "piid", "code"))
        if all(type(item) is int for item in (service, property_id, code)) and code == 0:
            values[(service, property_id)] = prop.get("value")
    rpm, power, mode, level = (values.get(key) for key in _PROPERTIES)
    if type(rpm) is not int or type(power) is not bool or type(mode) is not int:
        raise LanUnavailable("unavailable_readings")
    if mode not in {0, 1, 2} or type(level) is not int:
        raise LanUnavailable("unavailable_mode")
    return PurifierState(power=power, mode=("auto", "sleep", "manual")[mode], level=level, rpm=rpm)


def _read_xiaomi(config: XiaomiLanConfig, token: bytes, timeout: float) -> PurifierState:
    request_id = secrets.randbelow(0x7FFFFFFE) + 1
    request = {
        "id": request_id, "method": "get_properties",
        "params": [
            {"did": str(config.xiaomi_id), "siid": siid, "piid": piid}
            for siid, piid in _PROPERTIES
        ],
    }
    try:
        if len(token) != 16:
            raise LanUnavailable("invalid_credentials")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(timeout)
            sock.connect((config.host, 54321))
            sock.send(_HELLO)
            peer, stamp, _ = _header(sock.recv(512))
            if peer != config.xiaomi_id:
                raise LanUnavailable("unexpected_device")
            sock.send(_encode(request, peer, stamp, token))
            return _properties(_decode(sock.recv(2048), peer, request_id, token), peer)
    except (OSError, ValueError, TypeError, struct.error) as exc:
        raise LanUnavailable("transport_unavailable") from exc


async def read_xiaomi(config: XiaomiLanConfig, credentials: Path) -> PurifierState:
    def read() -> PurifierState:
        try:
            token = bytes.fromhex((credentials / config.token_file).read_text().strip())
        except (OSError, ValueError) as exc:
            raise LanUnavailable("missing_credentials") from exc
        return _read_xiaomi(config, token, timeout=1.5)

    return await asyncio.to_thread(read)
