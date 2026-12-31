// Which loading step is shown. No page or timer code, so it can be tested alone.
export function createStepState(total = 0) {
  let count = total; // items shown: 0 is the empty box
  let playing = false;
  const to = (n) => { count = Math.max(0, Math.min(total, n)); };
  return {
    get count() { return count; },
    get total() { return total; },
    get playing() { return playing; },
    next() { playing = false; to(count + 1); },
    back() { playing = false; to(count - 1); },
    reset() { playing = false; to(0); },
    goTo(n) { playing = false; to(n); },
    // Play continues from here, or starts again when everything is already loaded.
    play() { if (total) { if (count === total) to(0); playing = true; } },
    pause() { playing = false; },
    // One beat of playback.
    tick() { if (playing) { to(count + 1); playing = count < total; } },
  };
}
