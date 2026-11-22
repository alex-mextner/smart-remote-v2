"""ZHA remote gateway and universal published room-scene provider."""

from pathlib import Path
import json
import probatio as vol
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from .const import DOMAIN
from .runtime import Runtime
from .durable import DurableState


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    from . import websocket

    websocket.register(hass)

    async def find(call: ServiceCall):
        runtime = hass.data.get(DOMAIN)
        if not isinstance(runtime, Runtime):
            raise HomeAssistantError("Remote gateway is not loaded")
        await runtime.find(call.data["ieee"], call.data.get("seconds", 10))

    async def sync(call: ServiceCall):
        runtime = hass.data.get(DOMAIN)
        if not isinstance(runtime, Runtime):
            raise HomeAssistantError("Remote gateway is not loaded")
        await runtime.sync(call.data["ieee"])

    hass.services.async_register(
        DOMAIN,
        "find",
        find,
        schema=vol.Schema(
            {
                vol.Required("ieee"): str,
                vol.Optional("seconds", default=10): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=30)
                ),
            }
        ),
    )
    hass.services.async_register(
        DOMAIN, "sync", sync, schema=vol.Schema({vol.Required("ieee"): str})
    )
    return True


async def async_setup_entry(hass, entry) -> bool:
    def load():
        p = Path(hass.config.path(entry.data["bindings_file"]))
        if p.stat().st_size > 1_048_576:
            raise ValueError("configuration too large")
        data = json.loads(p.read_text())
        seed = Path(data.get("scene_file", "spatial_scene.json"))
        if seed.is_absolute() or ".." in seed.parts:
            raise ValueError("scene file must be inside HA configuration")
        path = Path(hass.config.path(str(seed)))
        if path.stat().st_size > 1_048_576:
            raise ValueError("scene too large")
        return data, json.loads(path.read_text())

    config, seed = await hass.async_add_executor_job(load)
    storage = DurableState(hass, hass.config.path(".storage", DOMAIN + "_durable.json"))
    saved = await storage.async_load() or {}
    runtime = Runtime(hass, config, saved.get("scene", seed), storage, saved)
    hass.data[DOMAIN] = runtime
    await runtime.start()
    return True


async def async_unload_entry(hass, entry) -> bool:
    runtime = hass.data.pop(DOMAIN, None)
    if isinstance(runtime, Runtime):
        await runtime.close()
    return True
