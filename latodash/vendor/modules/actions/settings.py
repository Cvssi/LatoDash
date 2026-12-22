GROUP = {"id": "powers", "label": "Server powers",
         "help": "Who may ask her to do things on the Discord server. On/off for all of it: Server actions (Features). Her "
                 "Discord role needs the matching permissions too; she tells you when one is missing (MODULES.md -> Server powers)."}
SETTINGS = [
    {"key": "powers_voice_who", "label": "Who can ask for voice things", "kind": "choice", "default": "trusted",
     "choices": ["owner", "trusted", "friends"],
     "help": "Move, mute, unmute or disconnect someone, and make her join or leave a voice channel. owner = only you; "
             "trusted = you + friends marked trusted (Friends card); friends = everyone on the friends list. "
             "Only you can have them used on yourself (except being moved or unmuted)."},
    {"key": "powers_mod_who", "label": "Who can ask for moderation", "kind": "choice", "default": "owner",
     "choices": ["owner", "trusted", "friends"],
     "help": "Deafen, timeout, rename, pin and delete messages. Her own status and the thinking switch are always only yours."},
]
