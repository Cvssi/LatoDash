GROUP = {"id": "selfcode", "label": "Her own code",
         "help": "She can look up how she works in her own code and explain it. Read-only: there is no way for her to change it."}
SETTINGS = [
    {"key": "mod_selfcode", "group": "modules", "label": "Knows her own code", "kind": "bool", "default": False,
     "help": "\"lato how do you decide when to reply?\" is answered from the real code instead of a guess."},
    {"key": "code_who", "label": "Who can ask about it", "kind": "choice", "default": "friends",
     "choices": ["owner", "trusted", "friends"],
     "help": "Her persona and her instructions are only ever shown to you."},
    {"key": "status_who", "label": "Who can ask about her hardware", "kind": "choice", "default": "trusted",
     "choices": ["owner", "trusted", "friends"],
     "help": "\"lato what gpus do you have / how hot are you\" is answered from the health check (cards, temps, model, version), "
             "not a guess."},
]
