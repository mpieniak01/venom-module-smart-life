# Adapted from letitbe-dull/xiaomi-vac (MIT, see LICENSE). QR and map reads only.

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import random
import time
from urllib.parse import parse_qs, urlparse

import requests

try:
    from Crypto.Cipher import ARC4
except ModuleNotFoundError:
    from Cryptodome.Cipher import ARC4
_LOGGER = logging.getLogger(__name__)


class CloudUnreachable(Exception):
    """Raised when a Xiaomi server couldn't be reached (timeout, DNS, connection)."""


class XiaomiCloud:
    def __init__(self):
        self.session_version: tuple[int, int] | None = None
        self._s = requests.session()
        self._agent = _agent()
        self._device_id = "".join((chr(random.randint(97, 122)) for _ in range(6)))
        self.ssecurity = None
        self.user_id = None
        self.service_token = None
        self.pass_token = None
        self.last_call_unreachable = False
        self._lp_url: str | None = None

    def qr_begin(self) -> tuple[bytes, str]:
        """Start QR login. Returns (QR image bytes, login URL).

        Must mirror the full two-step flow: serviceLogin (for _sign / qs /
        callback / serviceParam) then longPolling/loginUrl with all params.
        A minimal request yields a QR the Mi Home app rejects (error :70036),
        and we must serve Xiaomi's QR image (re-encoding it ourselves fails too).
        """
        h = {"User-Agent": self._agent}
        self._s.cookies.set("sdkVersion", "accountsdk-18.8.15", domain="mi.com")
        self._s.cookies.set("sdkVersion", "accountsdk-18.8.15", domain="xiaomi.com")
        self._s.cookies.set("deviceId", self._device_id, domain="mi.com")
        self._s.cookies.set("deviceId", self._device_id, domain="xiaomi.com")
        r = self._s.get(
            "https://account.xiaomi.com/pass/serviceLogin?sid=xiaomiio&_json=true",
            headers=h,
            timeout=10,
        )
        j = _to_json(r.text)
        service_param = parse_qs(urlparse(j.get("location", "")).query).get("serviceParam", [""])[0]
        data = {
            "_qrsize": "480",
            "qs": j.get("qs", "%3Fsid%3Dxiaomiio%26_json%3Dtrue"),
            "bizDeviceType": "",
            "callback": j.get("callback", "https://sts.api.io.mi.com/sts"),
            "_json": "true",
            "theme": "",
            "sid": "xiaomiio",
            "needTheme": "false",
            "showActiveX": "false",
            "serviceParam": service_param,
            "_local": "zh_CN",
            "_sign": j["_sign"],
            "_dc": str(int(time.time() * 1000)),
        }
        r = self._s.get(
            "https://account.xiaomi.com/longPolling/loginUrl", params=data, headers=h, timeout=10
        )
        jj = _to_json(r.text)
        self._lp_url = jj["lp"]
        png = self._s.get(jj["qr"], headers=h, timeout=10).content
        return (png, jj["loginUrl"])

    def qr_poll(self, timeout: int = 25) -> str:
        """Long-poll once for QR scan completion. Returns 'ok'|'waiting'|'fail'."""
        try:
            r = self._s.get(self._lp_url, headers={"User-Agent": self._agent}, timeout=timeout)
        except requests.exceptions.Timeout:
            return "waiting"
        if r.status_code != 200:
            return "waiting"
        j = _to_json(r.text)
        if j.get("code") != 0:
            return "waiting"
        self.user_id = j["userId"]
        self.ssecurity = j["ssecurity"]
        self.pass_token = j.get("passToken", self.pass_token)
        loc = j["location"]
        r = self._s.get(loc, headers={"User-Agent": self._agent}, timeout=10)
        self.service_token = r.cookies.get("serviceToken")
        return "ok" if self.service_token else "fail"

    def restore_session(self, user_id, ssecurity, service_token, pass_token=None) -> None:
        """Reuse a session captured at config-flow time (no re-login)."""
        self.user_id = user_id
        self.ssecurity = ssecurity
        self.service_token = service_token
        self.pass_token = pass_token

    def refresh(self) -> bool:
        """Renew ssecurity + serviceToken using the long-lived passToken.

        No password / captcha / 2FA. Returns True if a fresh session was minted.
        """
        if not self.pass_token or not self.user_id:
            return False
        h = {"User-Agent": self._agent}
        self._s.cookies.set("userId", str(self.user_id), domain="xiaomi.com")
        self._s.cookies.set("passToken", self.pass_token, domain="xiaomi.com")
        try:
            r = self._s.get(
                "https://account.xiaomi.com/pass/serviceLogin?sid=xiaomiio&_json=true",
                headers=h,
                cookies={"userId": str(self.user_id)},
                timeout=10,
            )
            j = _to_json(r.text)
            if "ssecurity" not in j or not j.get("location"):
                return False
            self.ssecurity = j["ssecurity"]
            self.pass_token = j.get("passToken", self.pass_token)
            r2 = self._s.get(j["location"], headers=h, timeout=10)
            token = r2.cookies.get("serviceToken")
        except requests.exceptions.RequestException:
            raise CloudUnreachable("Xiaomi unavailable") from None
        except Exception:
            return False
        if token:
            self.service_token = token
            return True
        return False

    def _api_url(self, server: str) -> str:
        return "https://" + ("" if server == "cn" else server + ".") + "api.io.mi.com/app"

    def _call(self, url: str, params: dict) -> dict | None:
        h = {
            "Accept-Encoding": "identity",
            "User-Agent": self._agent,
            "Content-Type": "application/x-www-form-urlencoded",
            "x-xiaomi-protocal-flag-cli": "PROTOCAL-HTTP2",
            "MIOT-ENCRYPT-ALGORITHM": "ENCRYPT-RC4",
        }
        ck = {
            "userId": str(self.user_id),
            "serviceToken": str(self.service_token),
            "yetAnotherServiceToken": str(self.service_token),
            "locale": "en_GB",
            "channel": "MI_APP_STORE",
        }
        nonce = base64.b64encode(
            os.urandom(8) + int(time.time() * 1000 / 60000).to_bytes(4, "big")
        ).decode()
        sn = self._signed_nonce(nonce)
        params["rc4_hash__"] = _enc_sig(url, sn, params)
        for k, v in params.items():
            params[k] = _enc_rc4(sn, v)
        params.update(
            {"signature": _enc_sig(url, sn, params), "ssecurity": self.ssecurity, "_nonce": nonce}
        )
        self.last_call_unreachable = False
        try:
            r = self._s.post(url, headers=h, cookies=ck, params=params, timeout=10)
        except requests.exceptions.RequestException:
            self.last_call_unreachable = True
            return None
        if r.status_code != 200:
            return None
        return json.loads(_dec_rc4(self._signed_nonce(params["_nonce"]), r.text))

    def _signed_nonce(self, nonce: str) -> str:
        h = hashlib.sha256(base64.b64decode(self.ssecurity) + base64.b64decode(nonce))
        return base64.b64encode(h.digest()).decode()

    def map_url(
        self,
        server: str,
        did: str,
        map_name: str = "0",
        endpoint: str = "get_interim_file_url_pro",
        obj_name: str | None = None,
    ) -> str | None:
        """Mint a signed download URL for one map object (`obj_name` overrides the guessed name).

        Tries the alternate endpoint (get_interim_file_url vs. _pro) on ANY
        failure, not just code -8 — some brands (observed live: 3irobotic-
        manufactured xiaomi.* models like ov42gl) reject the "wrong" endpoint
        for their account with other codes too (e.g. -6 "invalid config for
        fds"), and there's no complete list of which codes mean "wrong
        endpoint" vs. an actual dead object/session. Always trying both is
        more robust than chasing individual error codes.
        """
        obj = obj_name or f"{self.user_id}/{did}/{map_name}"
        resp = self._try_map_url(server, obj, endpoint)
        if resp is not None:
            return resp
        first_unreachable = self.last_call_unreachable
        alt = (
            "get_interim_file_url"
            if endpoint == "get_interim_file_url_pro"
            else "get_interim_file_url_pro"
        )
        alt_resp = self._try_map_url(server, obj, alt)
        if alt_resp is not None:
            _LOGGER.debug("map_url: %s failed, succeeded with %s", endpoint, alt)
            return alt_resp
        if first_unreachable and self.last_call_unreachable:
            raise CloudUnreachable(f"{server} map URL request timed out or failed to connect")
        return None

    def _try_map_url(self, server: str, obj_name: str, endpoint: str) -> str | None:
        resp = self._call(
            self._api_url(server) + f"/v2/home/{endpoint}", {"data": f'{{"obj_name":"{obj_name}"}}'}
        )
        try:
            return resp["result"]["url"]
        except (TypeError, KeyError):
            return None


def _agent() -> str:
    aid = "".join((chr(random.randint(65, 69)) for _ in range(13)))
    rt = "".join((chr(random.randint(97, 122)) for _ in range(18)))
    return f"{rt}-{aid} APP/com.xiaomi.mihome APPV/10.5.201"


def _to_json(text: str) -> dict:
    return json.loads(text.replace("&&&START&&&", ""))


def _enc_rc4(pw: str, payload: str) -> str:
    r = ARC4.new(base64.b64decode(pw))
    r.encrypt(bytes(1024))
    return base64.b64encode(r.encrypt(payload.encode())).decode()


def _dec_rc4(pw: str, payload: str) -> bytes:
    r = ARC4.new(base64.b64decode(pw))
    r.encrypt(bytes(1024))
    return r.encrypt(base64.b64decode(payload))


def _enc_sig(url: str, signed_nonce: str, params: dict) -> str:
    sp = ["POST", url.split("com")[1].replace("/app/", "/")]
    sp += [f"{k}={v}" for k, v in params.items()]
    sp.append(signed_nonce)
    return base64.b64encode(hashlib.sha1("&".join(sp).encode()).digest()).decode()
