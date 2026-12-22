// Browsers slow a hidden page's own timers down to one a minute, but not a worker's: this keeps the beat behind a game.
setInterval(() => postMessage(0), 1000);
