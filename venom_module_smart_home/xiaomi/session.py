"""One-time local Xiaomi Home QR login. No password, daemon or cloud login API."""

import json
import os
import tempfile
import time
from pathlib import Path

from .client import XiaomiCloud

ROOT = Path.home() / ".config/venom/xiaomi-map"
SESSION = ROOT / "session.json"
QR = ROOT / "login.png"


class LoginRequired(Exception):
    pass


def save(cloud: XiaomiCloud) -> None:
    data = {k: getattr(cloud, k) for k in ("user_id", "ssecurity", "service_token", "pass_token")}
    if not all(data[k] for k in ("user_id", "ssecurity", "service_token")):
        raise LoginRequired
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=ROOT, delete=False) as out:
        json.dump(data, out)
    os.replace(out.name, SESSION)


def restore() -> XiaomiCloud:
    try:
        if SESSION.is_symlink() or SESSION.stat().st_mode & 0o077:
            raise LoginRequired
        data = json.loads(SESSION.read_text())
        cloud = XiaomiCloud()
        cloud.restore_session(**data)
        return cloud
    except (OSError, ValueError, TypeError):
        raise LoginRequired from None


def login():
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    cloud = XiaomiCloud()
    image, _ = cloud.qr_begin()
    with os.fdopen(os.open(QR, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as file:
        file.write(image)
    try:
        print("Xiaomi Home QR:", QR, flush=True)
        end = time.monotonic() + 150
        while time.monotonic() < end:
            status = cloud.qr_poll(15)
            if status == "ok":
                save(cloud)
                print("Session saved.")
                return
            if status != "waiting":
                break
            time.sleep(1)
        raise LoginRequired
    finally:
        QR.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        login()
    except Exception:
        raise SystemExit("Xiaomi Home login failed or QR expired.") from None
