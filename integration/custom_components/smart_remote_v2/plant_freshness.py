"""Permission-aware nearby plant values. Geometry and state use distinct clocks."""

from datetime import datetime, timezone
from homeassistant.auth.permissions.const import POLICY_READ


def plant_details(hass, user, mapping, rows):
    now = datetime.now(timezone.utc)
    for row in rows:
        provenance = row["provenance"]
        stamp = provenance["timestamp"]
        row["geometry_age_s"] = (
            now.timestamp() - stamp
            if provenance["clock_id"] == "unix" and stamp <= now.timestamp()
            else None
        )
        values = {}
        for name, entity_id in mapping.get(row["id"], {}).items():
            if not user.is_admin and not user.permissions.check_entity(entity_id, POLICY_READ):
                continue
            state = hass.states.get(entity_id)
            reading = {"value": None, "unit": None, "last_updated": None, "age_s": None}
            if state is not None:
                reading["last_updated"] = state.last_updated.isoformat()
                reading["age_s"] = max(0, (now - state.last_updated).total_seconds())
                if state.state not in ("unknown", "unavailable"):
                    reading["value"] = state.state
                    reading["unit"] = state.attributes.get("unit_of_measurement")
            values[name] = reading
        row["readings"] = values
    return rows
