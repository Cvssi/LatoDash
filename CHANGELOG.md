# Changelog

## 1.7.1 (Dec 2026): everything since 1.1
Goes with LatoChan 2.28.

**New**
- Overview cards for alerts, scheduled jobs, mood, feedback, play time, reply lag and shows watched with her; several graphics cards.
- Tools: which engine and model she runs on (llama.cpp profiles or Ollama), graphics services, a second persona to switch to, prompt sizes,
  trusted friends, load the model after a reboot, wake the server over the network.
- Her eyes: this PC describes pictures of a stream for her with a small local model. The pictures don't leave the PC.

**Better**
- Every API call needs the dashboard's own header; SSH channels are always closed; text limits count characters, not bytes.

**Before you update from 1.1**
- Install the helpers in `server/` again and replace the sudo rules with the new `server/sudoers-latodash`.
- The server account in the examples is now `latodash`.

## 1.1.0
- Matched bot helpers: persona protocol 2, safe model switching, snapshot conflicts, stdin-only posting.

## 1.0.1
- Standalone release: demo mode works without the bot. Settings and GIFs tabs.

## 1.0.0
First release: overview, logs, API calls, tools, brain CLI.
