"""Authenticated universal scene API, separate schematic and metric geometry."""

import json
import math
import time
import probatio as vol
from homeassistant.components import websocket_api
from homeassistant.core import callback
from .const import DOMAIN
from .core.scene import RevisionConflict
from .plant_freshness import plant_details
from .scene_yaml import SceneYamlBusy, SceneYamlTooLarge


def _runtime(hass):
    r = hass.data.get(DOMAIN)
    if r is None:
        raise ValueError("Smart Remote scene provider is not loaded")
    return r


@websocket_api.websocket_command(
    {
        vol.Required("type"): "spatial_scene/get",
        vol.Optional("projection", default=False): bool,
    }
)
@callback
def get_scene(hass, connection, msg):
    r = _runtime(hass)
    connection.send_result(
        msg["id"], r.scene.projection() if msg["projection"] else r.scene.snapshot()
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): "spatial_scene/replace",
        vol.Required("expected_revision"): int,
        vol.Required("scene"): dict,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def replace_scene(hass, connection, msg):
    if len(json.dumps(msg["scene"], allow_nan=False).encode()) > 1_048_576:
        raise ValueError("scene too large")
    try:
        result = await _runtime(hass).replace_scene(
            msg["scene"], msg["expected_revision"]
        )
    except SceneYamlBusy as e:
        connection.send_error(msg["id"], "resource_busy", str(e))
        return
    except SceneYamlTooLarge as e:
        connection.send_error(msg["id"], "invalid_format", str(e))
        return
    except RevisionConflict as e:
        connection.send_error(msg["id"], "revision_conflict", str(e))
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({vol.Required("type"): "spatial_scene/subscribe"})
@callback
def subscribe(hass, connection, msg):
    _runtime(hass)

    @callback
    def changed(event):
        connection.send_event(msg["id"], event.data)

    connection.subscriptions[msg["id"]] = hass.bus.async_listen(
        "spatial_scene_changed", changed
    )
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): "spatial_scene/nearby",
        vol.Required("origin"): list,
        vol.Required("radius_m"): vol.Coerce(float),
        vol.Required("frame_id"): str,
        vol.Optional("kind"): str,
    }
)
@callback
def nearby(hass, connection, msg):
    runtime = _runtime(hass)
    result = runtime.scene.nearby(
        msg["origin"], msg["radius_m"], msg["frame_id"], msg.get("kind")
    )
    if msg.get("kind") == "plant":
        plant_details(hass, connection.user, runtime.config.get("plant_sensors", {}), result)
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "smart_remote_v2/position",
        vol.Required("ieee"): str,
        vol.Required("position_m"): list,
        vol.Required("frame_id"): str,
        vol.Required("accuracy_m"): vol.Coerce(float),
        vol.Optional("valid_for_s", default=2.0): vol.Coerce(float),
        vol.Optional("expires_at_unix_ms"): int,
    }
)
@websocket_api.require_admin
@callback
def position(hass, connection, msg):
    validity = msg["valid_for_s"]
    if "expires_at_unix_ms" in msg:
        expiry = msg["expires_at_unix_ms"]
        if type(expiry) is not int or not 0 < expiry < 2**53:
            raise ValueError("invalid position expiry")
        remaining = expiry/1000-time.time()
        if not math.isfinite(remaining) or not 0 < remaining <= 2.0:
            raise ValueError("position expired or publisher clock is unsynchronized")
        validity = min(validity, remaining)
    _runtime(hass).set_position(
        msg["ieee"],
        msg["position_m"],
        msg["frame_id"],
        msg["accuracy_m"],
        validity,
    )
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): "smart_remote_v2/calibrate",
        vol.Required("ieee"): str,
        vol.Required("target_slot"): int,
    }
)
@websocket_api.require_admin
@callback
def calibrate(hass, connection, msg):
    _runtime(hass).calibrate(msg["ieee"], msg["target_slot"])
    connection.send_result(msg["id"])


def register(hass):
    for handler in (get_scene, replace_scene, subscribe, nearby, position, calibrate):
        websocket_api.async_register_command(hass, handler)
