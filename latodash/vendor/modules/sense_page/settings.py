GROUP = {"id": "sense_page", "label": "Show Lato page", "help": "How she gets to see a stream: the streamer shares their screen with her on a web page."}
SETTINGS = [
    {"key": "mod_sense_page", "group": "modules", "label": "Show Lato page", "kind": "bool", "default": False,
     "help": "The streamer clicks a button and shares their screen with her on a web page, no download. Needs SHOW_PAGE and "
             "SHOW_CHANNEL in /etc/latochan-ids.env (MODULES.md)."},
    {"key": "page_own_eyes", "label": "Look by herself when your PC is off", "kind": "bool", "default": False,
     "help": "Her own model reads one picture a minute. Slow (5-14 s each), and her replies wait for it. Off = without your PC "
             "she's there but can't see."},
]
