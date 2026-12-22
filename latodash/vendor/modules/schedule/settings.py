GROUP = {"id": "schedule", "label": "Later", "help": "Timed and conditional jobs: \"lato remind me in 20 min\", "
         "\"lato dm nova at 8 that dota's starting\", \"lato lights off when it gets dark\"."}
SETTINGS = [
    {"key": "mod_schedule", "group": "modules", "label": "Do things later", "kind": "bool", "default": True,
     "help": "She can remind people, send a DM or switch a light at a time (in 5 min, at 8, tomorrow 9am) or at sunset / when it gets dark."},
    {"key": "schedule_who", "label": "Who can ask her to do things later", "kind": "choice", "default": "friends",
     "choices": ["owner", "trusted", "friends"],
     "help": "Plain reminders. A scheduled DM or light also needs that feature's own permission, checked again when it runs."},
    {"key": "schedule_max_per_person", "label": "Jobs waiting per person", "kind": "int", "default": 5, "min": 1, "max": 30, "step": 1,
     "help": "You (the owner) get four times this."},
    {"key": "schedule_max_days", "label": "Furthest ahead", "kind": "int", "default": 7, "min": 1, "max": 30, "step": 1, "unit": "days",
     "help": ""},
    {"key": "schedule_grace_min", "label": "Late start allowed", "kind": "int", "default": 10, "min": 0, "max": 120, "step": 5, "unit": "min",
     "help": "If she was down when a job was due, it still runs this late; after that she says she missed it."},
    {"key": "schedule_announce", "label": "Says when a job ran", "kind": "bool", "default": True,
     "help": "A small grey line where it was asked (\"⏰ done: lights off\"). Failures are always mentioned."},
    {"key": "followups", "label": "Checks in on things by herself", "kind": "bool", "default": True,
     "help": "When someone mentions something coming up (an interview, a match, the dentist), she may ask how it went later."},
    {"key": "followup_max_pending", "label": "Follow-ups waiting per person", "kind": "int", "default": 3, "min": 1, "max": 10, "step": 1,
     "help": "At most one new one per person per day either way."},
]
