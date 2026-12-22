GROUP = {"id": "examples", "label": "Her best replies",
         "help": "A few of her replies you gave 👍 go into her instructions as examples of how she talks."}
SETTINGS = [
    {"key": "mod_examples", "group": "modules", "label": "Learns from her best replies", "kind": "bool", "default": False,
     "help": "Shows her up to a handful of the replies you rated 👍, as examples of her own voice. Needs the Feedback module on, "
             "and your ratings. Picked once a day, so her instructions stay the same between messages."},
    {"key": "examples_n", "label": "How many examples", "kind": "int", "default": 5, "min": 1, "max": 10, "step": 1},
    {"key": "examples_funny_n", "label": "Funniest replies shown", "kind": "int", "default": 3, "min": 0, "max": 8, "step": 1,
     "help": "Her replies that got the biggest laugh reactions (:bigfan:, 💀, 🤣, 😂) from you and friends. 0 = none."},
    {"key": "examples_days", "label": "From the last (days)", "kind": "int", "default": 60, "min": 7, "max": 365, "step": 1, "unit": "days"},
]
