# LatoDash

A web dashboard for a [LatoChan](https://github.com/Cvssi/LatoChan-Bot) server. It runs on your PC, only your PC can open it, and it
reaches the server over one SSH connection. Nothing is installed as a service on the server and no port is opened there.

Current version: **1.7.1**

## Try it without a server

Windows: double-click `LatoDash demo.bat`. Linux or macOS, with Python 3.11 or later:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m latodash --demo --port 8766
```

Then open <http://localhost:8766>. Everything in the demo is made up.

## What's in it

| Tab | What it's for |
|---|---|
| **Overview** | Is she up, how fast is the model, graphics cards, memory, disk, alerts, scheduled jobs, mood, play time, shows watched with her |
| **Logs** | Live journal of the bot, the model engines and the kernel, with filters and search. It contains message text |
| **API calls** | Every model request and reply, with tokens and speed |
| **Settings** | Every live setting, built from the schema the bot reports |
| **GIFs** | Her gif library, per mood |
| **Tools** | Restart, on and off, persona and notes editors, friends, lights, reminders, which model she runs on, her eyes for streams |
| **Brain CLI** | Talk to the model directly, with speed shown |

## Connect it to your server

[Getting started](GETTING_STARTED.md) has the steps: an SSH key of its own, a pinned host key, and narrow sudo rules (`server/sudoers-latodash`).

## Safety

- Listens on 127.0.0.1 only; checks Host and Origin, needs its own header for changes, strict Content-Security-Policy.
- What you type goes to the server over stdin, never into a command line.
- Keep `config.toml`, `keys/` and `logs/` private; they're git-ignored.

## Development

```sh
python -m pip install -r requirements-dev.txt
python -m pytest
python -m ruff check .
```

`latodash/vendor/` holds copies of the bot's settings schema and gif rules for the demo and the tests. Don't edit them here.

## License

[MIT](LICENSE).
