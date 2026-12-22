GROUP = {"id": "homeassistant", "label": "Home Assistant",
         "help": "Plugs, lights, sensors, who's home and media players through your local Home Assistant. "
                 "Needs HA_TOKEN + the entity list (MODULES.md -> Home Assistant)."}
SETTINGS = [
    {"key": "mod_homeassistant", "group": "modules", "label": "Home Assistant", "kind": "bool", "default": False,
     "help": "She can see and switch the devices you list in entities.json, through Home Assistant on the server."},
    {"key": "ha_who", "label": "Who can switch things", "kind": "choice", "default": "owner",
     "choices": ["owner", "trusted", "friends"],
     "help": "owner = only you; trusted = you + trusted friends; friends = everyone on the friends list. "
             "Only devices marked switch/ask in entities.json; 'never' devices are never switched."},
    {"key": "ha_read_who", "label": "Who can see readings", "kind": "choice", "default": "trusted",
     "choices": ["owner", "trusted", "friends"],
     "help": "Who she tells about sensor readings, who's home and device states (and who can set rules on them). "
             "A device's own read_who in entities.json can make it stricter."},
    {"key": "ha_poll_s", "label": "Check devices every (s)", "kind": "int", "default": 30, "min": 10, "max": 300, "step": 5,
     "help": "How often she checks the listed devices for changes (for rules like 'when the door opens'). "
             "Only while the module is on; slows down by itself while Home Assistant is down."},
]
