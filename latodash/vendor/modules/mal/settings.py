GROUP = {"id": "mal", "label": "Her MyAnimeList", "help": "She keeps her own anime list on myanimelist.net. Everybody on the internet can see that list."}
SETTINGS = [
    {"key": "mod_mal", "group": "modules", "label": "Her MyAnimeList", "kind": "bool", "default": False,
     "help": "Anime she watched with you goes on her public list by itself. Needs MAL_CLIENT_ID and one sign-in (sudo lato-mal login)."},
    {"key": "mal_who", "label": "Who can suggest anime", "kind": "choice", "default": "friends", "choices": ["owner", "trusted", "friends"],
     "help": "Whose suggestions she may put on \"plan to watch\". She decides if she wants it. All your friends can ask what's on her list."},
    {"key": "mal_change_who", "label": "Who can have her change it", "kind": "choice", "default": "trusted", "choices": ["owner", "trusted", "friends"],
     "help": "Who can ask her to put a show on hold or dropped, or to write a comment on it (\"lato drop that show\")."},
    {"key": "mal_drop_days", "label": "Drops a show after", "kind": "int", "default": 60, "min": 0, "max": 365,
     "help": "Days without a new episode before she puts it on dropped by herself. Half of that: on hold. 0 = never by herself."},
    {"key": "mal_say", "label": "Says so in the chat", "kind": "bool", "default": True,
     "help": "A short line in the voice channel's chat when an episode goes on her list, or a show is finished and scored."},
]
