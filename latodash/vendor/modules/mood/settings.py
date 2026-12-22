GROUP = {"id": "mood", "label": "Mood", "help": "Her inner state: energy (time of day, just woken up), annoyance (told off, "
         "spammed, ignored) and how fond she is of each person. It nudges the Personality dials up or down."}
SETTINGS = [
    {"key": "mod_mood", "group": "modules", "label": "Mood", "kind": "bool", "default": True,
     "help": "She gets crankier early in the morning or when annoyed, and warmer with people who are nice to her."},
    {"key": "mood_strength", "label": "How much her mood shows", "kind": "int", "default": 5, "min": 0, "max": 10, "step": 1,
     "help": "0 = the Personality dials exactly as set; 5 = noticeable; 10 = big swings."},
    {"key": "mood_note", "label": "Tells her how she feels", "kind": "bool", "default": True,
     "help": "A short line like \"you're tired, you just woke up\" so she can play it, not just the dial changes."},
]
