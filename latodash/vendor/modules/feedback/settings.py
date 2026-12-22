GROUP = {"id": "feedback", "label": "Feedback", "help": "👍 or 👎 on one of her messages is kept with what was said, so her bad answers can be looked at."}
SETTINGS = [
    {"key": "mod_feedback", "group": "modules", "label": "Feedback", "kind": "bool", "default": False,
     "help": "Remembers 👍 / 👎 from you and friends on her messages. She isn't told about them and doesn't change by itself."},
    {"key": "feedback_keep_days", "label": "Keep her messages for voting", "kind": "int", "default": 30, "min": 1, "max": 180, "step": 1, "unit": "days",
     "help": "Messages nobody voted on are forgotten after this. Voted ones are kept a year."},
    {"key": "rate_nudge", "label": "Evening reminder to rate her", "kind": "bool", "default": False,
     "help": "Once an evening she DMs you if you haven't rated any of her messages today and enough are waiting. "
             "Never while she's asleep, nor when you're in a voice channel or on do-not-disturb."},
    {"key": "rate_nudge_hour", "label": "Remind from (hour, UK)", "kind": "int", "default": 20, "min": 17, "max": 23, "step": 1},
    {"key": "rate_nudge_min", "label": "Only when at least this many are waiting", "kind": "int", "default": 10, "min": 1, "max": 100, "step": 1},
]
