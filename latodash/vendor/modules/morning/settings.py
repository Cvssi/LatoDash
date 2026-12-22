GROUP = {"id": "morning", "label": "Good morning", "help": "Most mornings she opens the chat by herself at a random time, "
         "with a different kind of message each day."}
SETTINGS = [
    {"key": "mod_morning", "group": "modules", "label": "Morning messages", "kind": "bool", "default": False,
     "help": "She says good morning by herself at a random time in the window below (not every day, never twice the same way)."},
    {"key": "morning_from", "label": "Earliest", "kind": "int", "default": 8, "min": 5, "max": 12, "step": 1, "unit": "o'clock",
     "help": "UK time. Her time for the day is picked at random between these two."},
    {"key": "morning_to", "label": "Latest", "kind": "int", "default": 11, "min": 6, "max": 14, "step": 1, "unit": "o'clock",
     "help": "She speaks before this hour."},
    {"key": "morning_chance", "label": "Chance per day", "kind": "int", "default": 70, "min": 0, "max": 100, "step": 5, "unit": "%",
     "help": "So it isn't clockwork. Skipped anyway if the chat is already busy that morning, or in quiet hours."},
    {"key": "morning_weather", "label": "Can mention the weather", "kind": "bool", "default": True,
     "help": "From the weather station. While morning messages are on, the separate weather morning line is skipped."},
    {"key": "morning_wordle", "label": "Can nudge about wordle", "kind": "bool", "default": True, "help": ""},
    {"key": "morning_thought", "label": "Random thought / question / hot take", "kind": "bool", "default": True, "help": ""},
    {"key": "morning_today", "label": "What's coming up today", "kind": "bool", "default": True,
     "help": "Things scheduled for today (\"lato remind me at 6...\")."},
    {"key": "morning_yesterday", "label": "Something she noticed yesterday", "kind": "bool", "default": True,
     "help": "From the activity watcher, e.g. someone played 6 hours of a game."},
    {"key": "morning_gif", "label": "Sometimes adds a gif", "kind": "bool", "default": True, "help": ""},
    {"key": "morning_ping", "label": "Pings you", "kind": "bool", "default": False, "help": "Off = she just posts, no ping."},
]
