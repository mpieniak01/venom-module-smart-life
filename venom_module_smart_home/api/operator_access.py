from fastapi import Request
from venom_core.api import transport_access


def is_same_origin_request(request: Request) -> bool:
    # Preserve loopback and HTTP LAN behavior with older versions of Venom core.
    check = getattr(transport_access, "is_same_origin_request", None)
    if check is not None:
        return check(request)
    return request.headers.get("origin") == f"{request.url.scheme}://{request.url.netloc}"
