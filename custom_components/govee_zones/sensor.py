"""Says what is playing."""

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ZonesEntry
from .const import DOMAIN


async def async_setup_entry(hass: HomeAssistant, entry: ZonesEntry, add: AddConfigEntryEntitiesCallback) -> None:
    """Add the sensor."""
    add([Playing(entry)])


class Playing(SensorEntity):
    """How many lamps are in a mode, and which."""

    _attr_has_entity_name = True
    _attr_translation_key = "playing"
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _unrecorded_attributes = frozenset({"lamps"})

    def __init__(self, entry: ZonesEntry) -> None:
        self._zones = entry.runtime_data
        self._attr_unique_id = f"{entry.entry_id}_playing"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name="Govee Zones", entry_type=DeviceEntryType.SERVICE
        )

    @property
    def native_value(self) -> int:
        return len(self._zones.playing)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"lamps": self._zones.playing}

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._zones.listen(self.async_write_ha_state))
