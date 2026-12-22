GROUP = {"id": "watch", "label": "Watching streams", "help": "She joins when someone goes live and watches along."}
SETTINGS = [
    {"key": "mod_watch", "group": "modules", "label": "Watch streams", "kind": "bool", "default": False,
     "help": "She sits in the voice channel (muted and deafened) while someone streams, and talks about it in that channel's chat."},
    {"key": "watch_autojoin", "label": "Joins by herself for", "kind": "choice", "default": "friends",
     "choices": ["off", "owner", "friends"],
     "help": "off = only when asked (\"lato join vc\"). owner = your streams. friends = yours and your friends'."},
    {"key": "watch_chat", "label": "Comments by herself", "kind": "bool", "default": True,
     "help": "Off = she watches and only answers when someone talks to her."},
    {"key": "watch_stay", "label": "Stays after a stream", "kind": "int", "default": 3, "min": 0, "max": 15, "step": 1, "unit": "minutes",
     "help": "She hangs around in the call for about this long, then says bye with something silly she's off to do. Longer while people are "
             "talking to her. 0 = she leaves right away without a word. Needs \"Comments by herself\"."},
    {"key": "watch_focus", "label": "Focused while she watches", "kind": "bool", "default": True,
     "help": "While she can see a stream she only talks in that channel's chat and with people in the call. Other pings, replies and DMs wait, "
             "and get an answer when the stream is over. Someone who may really not be okay always gets through."},
    {"key": "watch_shows", "label": "Keeps track of shows", "kind": "bool", "default": True,
     "help": "On your own streams she notices when it's an episode or a film, reads the subtitles, and remembers which episode it was, who watched and "
             "what happened, with a summary and character notes she writes herself. See them with lato-watched."},
    {"key": "watch_log", "label": "Log of your own streams", "kind": "bool", "default": True,
     "help": "What she saw and what she said while you streamed, as a text file on the server, deleted after 14 days. Never pictures, never what "
             "other people wrote, and never a friend's stream."},
    {"key": "watch_ask_chance", "label": "Asks to watch: someone says they'll play", "kind": "int", "default": 10, "min": 0,
     "max": 100, "step": 1, "unit": "%", "help": "The chance that she asks if she can watch. Rolled once per person per day, not in quiet hours; she "
                                                "asks nobody twice a day. 0 = never."},
    {"key": "watch_ask_launch", "label": "Asks to watch: someone starts a game", "kind": "int", "default": 3, "min": 0,
     "max": 100, "step": 1, "unit": "%", "help": "The same when Discord shows that they started a game. Rolled once per person, game and day. Needs the "
                                                "Activity watcher. 0 = never."},
    {"key": "watch_chat_gap", "label": "At most one comment every", "kind": "int", "default": 4, "min": 1, "max": 30,
     "step": 1, "unit": "minutes", "help": "She only comments when something happened, and never more often than this. Twice as long when nobody "
                                "reacts to three in a row."},
]
