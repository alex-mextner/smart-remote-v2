"""ZHA remote gateway and universal published room-scene provider."""

import asyncio
from contextlib import suppress
from pathlib import Path
import json
import probatio as vol
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from .const import DOMAIN
from .runtime import Runtime
from .durable import DurableState
from .scene_yaml import YamlSceneState, read_scene, yaml_path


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
        if "scene_yaml_file" in data:
            if data.get("scene_only") is not True or "scene_file" in data:
                raise ValueError("scene_yaml_file needs standalone mode and a single scene authority")
            path = yaml_path(Path(hass.config.path()), data["scene_yaml_file"])
            return data, read_scene(path), path
        seed = Path(data.get("scene_file", "spatial_scene.json"))
        if seed.is_absolute() or ".." in seed.parts:
            raise ValueError("scene file must be inside HA configuration")
        path = Path(hass.config.path(str(seed)))
        if path.stat().st_size > 1_048_576:
            raise ValueError("scene too large")
        return data, json.loads(path.read_text()), None

    config, seed, path = await hass.async_add_executor_job(load)
    storage = DurableState(hass, hass.config.path(".storage", DOMAIN + "_durable.json"))
    saved = await storage.async_load() or {}
    if path is not None:
        if "scene" in saved and saved["scene"] != seed:
            raise ValueError("Export the current full published scene to YAML before migration")
        if saved and saved.get("scene_yaml_file") != config["scene_yaml_file"]:
            if saved.get("scene_yaml_file") or saved.get("sessions") or saved.get("host_sequences"):
                raise ValueError("Explicit offline migration required for existing gateway state")
            await storage.async_save({"scene_yaml_file": config["scene_yaml_file"]})
        elif not saved:
            await storage.async_save({"scene_yaml_file": config["scene_yaml_file"]})
        storage = YamlSceneState(hass, path, seed)
        saved = {}
    elif "scene_yaml_file" in saved:
        raise ValueError("Export the latest YAML scene before switching persistence mode")
    runtime = Runtime(hass, config, saved.get("scene", seed), storage, saved)
    try:
        await runtime.start()
    except (Exception, asyncio.CancelledError):
        with suppress(Exception, asyncio.CancelledError):
            await runtime.close(persist=False)
        raise
    hass.data[DOMAIN] = runtime
    return True


async def async_unload_entry(hass, entry) -> bool:
    runtime = hass.data.pop(DOMAIN, None)
    if isinstance(runtime, Runtime):
        await runtime.close()
    return True
