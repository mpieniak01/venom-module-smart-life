"""One-time local Xiaomi Home QR login. No password, daemon or cloud login API."""

import argparse
import fcntl
import json
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from .client import XiaomiCloud

ROOT = Path.home() / ".config/venom/xiaomi-map"
SESSION = ROOT / "session.json"


class LoginRequired(Exception):
    pass


@contextmanager
def _locked():
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(ROOT, os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def disconnect() -> None:
    with _locked():
        SESSION.unlink(missing_ok=True)


def save(cloud: XiaomiCloud, *, renewal: bool = False) -> None:
    data = {k: getattr(cloud, k) for k in ("user_id", "ssecurity", "service_token", "pass_token")}
    if not all(data[k] for k in ("user_id", "ssecurity", "service_token")):
        raise LoginRequired
    with _locked():
        if renewal:
            try:
                current = SESSION.lstat()
            except FileNotFoundError:
                raise LoginRequired from None
            if (current.st_ino, current.st_ctime_ns) != cloud.session_version:
                raise LoginRequired
        out = tempfile.NamedTemporaryFile(mode="w", dir=ROOT, delete=False)
        try:
            with out:
                json.dump(data, out)
            os.replace(out.name, SESSION)
            info = SESSION.stat()
            cloud.session_version = (info.st_ino, info.st_ctime_ns)
        finally:
            Path(out.name).unlink(missing_ok=True)


def restore() -> XiaomiCloud:
    try:
        with os.fdopen(os.open(SESSION, os.O_RDONLY | os.O_NOFOLLOW)) as file:
            info = os.fstat(file.fileno())
            if SESSION.is_symlink() or info.st_mode & 0o077:
                raise LoginRequired
            data = json.load(file)
        cloud = XiaomiCloud()
        cloud.restore_session(**data)
        cloud.session_version = (info.st_ino, info.st_ctime_ns)
        return cloud
    except (OSError, ValueError, TypeError):
        raise LoginRequired from None


def login():
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    cloud = XiaomiCloud()
    try:
        image, _ = cloud.qr_begin()
        with tempfile.NamedTemporaryFile(dir=ROOT, prefix="login-", suffix=".png") as file:
            file.write(image)
            file.flush()
            print("Xiaomi Home QR:", file.name, flush=True)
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
        cloud._s.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--disconnect", action="store_true")
    args = parser.parse_args()
    if args.disconnect:
        disconnect()
        raise SystemExit(0)
    try:
        login()
    except Exception:
        raise SystemExit("Xiaomi Home login failed or QR expired.") from None
