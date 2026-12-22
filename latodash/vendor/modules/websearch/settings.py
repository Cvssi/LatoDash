GROUP = {"id": "websearch", "label": "Web search",
         "help": "She can look things up on the web through the server's own SearXNG (no API key, no tracking). "
                 "Setup: MODULES.md -> Web search."}
SETTINGS = [
    {"key": "mod_websearch", "group": "modules", "label": "Web search", "kind": "bool", "default": False,
     "help": "She can search the web ([[SEARCH]]) and read a link ([[READ]]) when someone asks. Needs SearXNG on the server."},
    {"key": "search_who", "label": "Who can make her look things up", "kind": "choice", "default": "owner",
     "choices": ["owner", "trusted", "friends"],
     "help": "owner = only you; trusted = you + trusted friends; friends = everyone on the friends list."},
    {"key": "search_eager", "label": "Look up facts even when she doesn't", "kind": "bool", "default": True,
     "help": "A question after a specific real-world fact (a plot, a range, a price, opening times, a build...) gets searched "
             "even if she answers from memory. Off = only when she asks to, or it's about something new, or a fact of hers "
             "is questioned."},
    {"key": "search_daily_cap", "label": "Look-ups per day", "kind": "int", "default": 30, "min": 1, "max": 500, "step": 1,
     "help": "Searches + page reads per day for everyone else together. You're not limited."},
]
