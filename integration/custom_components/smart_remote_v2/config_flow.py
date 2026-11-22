"""One local gateway; all device/entity bindings stay in a private JSON file."""

from pathlib import Path
import json
import probatio as vol
from homeassistant import config_entries
from .const import DOMAIN


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        errors = {}
        if user_input is not None:
            filename = user_input["bindings_file"]
            try:
                p = Path(filename)
                if p.is_absolute() or ".." in p.parts or p.suffix != ".json":
                    raise ValueError("relative JSON path required")

                def load():
                    path = Path(self.hass.config.path(filename))
                    if path.stat().st_size > 1_048_576:
                        raise ValueError("configuration too large")
                    data = json.loads(path.read_text())
                    if (
                        not isinstance(data, dict)
                        or not data.get("remotes")
                        or not data.get("targets")
                    ):
                        raise ValueError("missing remotes/targets")
                    return data

                await self.hass.async_add_executor_job(load)
                return self.async_create_entry(title="Smart Remote v2", data=user_input)
            except (OSError, ValueError, TypeError):
                errors["base"] = "invalid_config"
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {vol.Required("bindings_file", default="smart_remote_v2.json"): str}
            ),
            errors=errors,
        )
