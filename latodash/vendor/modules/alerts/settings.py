GROUP = {"id": "alerts", "label": "Alerts",
         "help": "She DMs you when something is wrong with the server or with her. Needs the health check: "
                 "sudo bash ~/latochan-stage/deploy/install-health.sh (MODULES.md -> Alerts)."}
SETTINGS = [
    {"key": "mod_alerts", "group": "modules", "label": "Alerts", "kind": "bool", "default": False,
     "help": "She DMs you when a GPU, service, disk or she herself has a problem, and after the server died. Needs the "
             "health check installed first (MODULES.md -> Alerts)."},
    {"key": "alerts_gpu_temp", "label": "GPU too hot at", "kind": "int", "default": 85, "min": 60, "max": 100, "step": 1,
     "unit": "°C", "help": "Core temperature that counts as critical (LatoDash warns at the same 85 °C)."},
    {"key": "alerts_disk_pct", "label": "Disk nearly full at", "kind": "int", "default": 90, "min": 50, "max": 99,
     "step": 1, "unit": "%", "help": "Used space on / or her data folder."},
    {"key": "alerts_ram_pct", "label": "RAM nearly full below", "kind": "int", "default": 5, "min": 1, "max": 50,
     "step": 1, "unit": "% free", "help": "Free (available) memory left."},
    {"key": "alerts_escalate_min", "label": "Tell a friend after", "kind": "int", "default": 15, "min": 0, "max": 240,
     "step": 5, "unit": "min", "help": "Critical alerts only: if you haven't replied or reacted to her DM by then, she "
                                     "asks the trusted friend she talks with most to get hold of you (no details). 0 = never."},
    {"key": "alerts_repeat_hours", "label": "Remind every", "kind": "float", "default": 6, "min": 1, "max": 72,
     "step": 1, "unit": "h", "help": "While a problem is still there, she mentions it again this often."},
    {"key": "alerts_self", "label": "Her own failures", "kind": "bool", "default": True,
     "help": "Also tell you when her own things keep failing (lamp, look-ups, DMs: 3 times in an hour) or a part of "
             "her switched itself off after crashing."},
]
