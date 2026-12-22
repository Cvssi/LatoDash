GROUP = {"id": "wordle", "label": "Wordle", "help": "She plays the daily Wordle (NYT puzzle) for real. Ask her: \"lato do today's wordle\"."}
SETTINGS = [
    {"key": "mod_wordle", "group": "modules", "label": "Wordle", "kind": "bool", "default": True,
     "help": "She can play the daily Wordle when asked, and reacts to Wordle grids people post."},
    {"key": "wordle_hints", "label": "Give her the list of words that still fit", "kind": "bool", "default": True,
     "help": "Off = 'dumb mode': she guesses on her own and loses more."},
    {"key": "wordle_friends", "label": "Friends can ask her to play", "kind": "bool", "default": True, "help": "Off = only you."},
    {"key": "wordle_auto", "label": "Plays by herself every day", "kind": "bool", "default": False,
     "help": "Posts her result in the main channel once a day at the hour below (UK time)."},
    {"key": "wordle_auto_hour", "label": "Daily play time", "kind": "int", "default": 10, "min": 0, "max": 23, "step": 1, "unit": "o'clock"},
]
