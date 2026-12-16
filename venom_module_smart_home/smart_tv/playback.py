"""Use the existing allowlisted television and scene controls."""

import os

from fastapi import HTTPException

from .streaming import SERVICES, title_link


async def launch(entity_id, provider_id, provider_name, link, scene):
    # The parent router imports the Smart TV routes during module registration.
    from ..api import smart_home as home

    config, token = home.load_config()
    device = home.configured_device(config, entity_id)
    settings = device.television
    if not settings:
        raise HTTPException(403, "television_control_not_allowed")
    names = SERVICES[provider_id][1] if provider_id in SERVICES else (provider_name,)
    if settings.app_allowlist is not None and not set(names).intersection(settings.app_allowlist):
        raise HTTPException(422, "television_app_unavailable")
    scene_id = os.getenv("SMART_TV_CINEMA_SCENE")
    if scene and not scene_id:
        raise HTTPException(422, "scene_unavailable")
    async with home.home_assistant_client(token) as client:
        current = await home.read_device(client, device)
        if home.observed_power_state(current) == "off":
            result = await home.apply_power(device, token, "on")
            if not result.confirmed:
                raise HTTPException(409, "television_power_unconfirmed")
            current = result.device
        tv = current.television
        if not tv or tv.power.state != "on":
            raise HTTPException(409, "device_unavailable")
        app = next((x for x in tv.apps if x in names), None)
        if not app:
            raise HTTPException(422, "television_app_unavailable")
        level = "app"
        url = title_link(provider_id, link)
        if settings.remote and tv.remote and url:
            try:
                await home.query(
                    client,
                    "POST",
                    "services/remote/turn_on",
                    json={"entity_id": settings.remote, "activity": url},
                    timeout=15.0,
                )
                level = "title"
            except HTTPException as exc:
                if exc.status_code != 502 or exc.detail != "home_assistant_error":
                    raise
        if level == "app":
            await home.apply_tv(device, token, home.AppCommand(action="app", option=app))
    if scene:
        try:
            result = await home.run_scene(scene_id)
        except (HTTPException, home.SceneNotFound):
            return {"level": level, "scene_failed": True}
        if result.get("confirmed") is False:
            return {"level": level, "scene_failed": True}
    return {"level": level}
