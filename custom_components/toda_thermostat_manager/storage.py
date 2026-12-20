import json
import os
from homeassistant.core import HomeAssistant
from .const import STORAGE_FILE

class ThermostaatStorage:
    def __init__(self, hass: HomeAssistant):
        self.hass = hass
        self.path = hass.config.path(f".storage/{STORAGE_FILE}")
        self.ensure_file()

    def ensure_file(self):
        if not os.path.exists(self.path):
            self.save([])

    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                return json.load(f)
        except:
            return []

    def save(self, data):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    def add(self, entity):
        items = self.load()
        if entity not in items:
            items.append(entity)
            self.save(items)

    def remove(self, entity):
        items = self.load()
        if entity in items:
            items.remove(entity)
            self.save(items)

    def get_all(self):
        return self.load()
