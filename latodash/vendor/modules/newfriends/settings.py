GROUP = {"id": "newfriends", "label": "New friends",
         "help": "Someone she has barely talked to gets a warm first impression instead of the guarded treatment."}
SETTINGS = [
    {"key": "mod_newfriends", "group": "modules", "label": "New friends get a hello", "kind": "bool", "default": False,
     "help": "The first few times a new friend talks to her, she's told to make a good first impression: curious about them, "
             "warm in her own way, no one-word answers."},
    {"key": "newfriend_replies", "label": "Counts as new for her first", "kind": "int", "default": 6, "min": 1, "max": 30,
     "step": 1, "unit": "replies", "help": "After this many of her replies to them, they're a normal friend."},
    {"key": "newfriend_known_msgs", "label": "...unless they've already sent", "kind": "int", "default": 80, "min": 10,
     "max": 2000, "step": 10, "unit": "messages",
     "help": "People with this many messages in her log already count as known (so existing friends never get it)."},
]
