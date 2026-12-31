// Connects the loading controls to the 3D view. Follows the step order from the backend.
import { createStepState } from './step-state.js';

const $ = (id) => document.getElementById(id);
const PLAY_MS = 1200;

// `onStep(count, { highlight, animate })` draws the first `count` items.
export function createStepPlayer(onStep) {
  let texts = [];
  let words = {};
  let state = createStepState();
  let timer = null;

  function update(animate = false) {
    const { count, total, playing } = state;
    if (!playing) {
      clearInterval(timer);
      timer = null;
    }
    $('step-play').textContent = playing ? 'Pause' : 'Play';
    $('step-slider').value = count;
    $('step-reset').disabled = $('step-back').disabled = count === 0;
    $('step-next').disabled = count === total;
    $('step-text').textContent = count === 0
      ? (words.start ?? `Empty box. ${total} items to load.`)
      : `Step ${count} of ${total}: ${texts[count - 1]}`;
    [...$('items').children].forEach((row, i) => {
      row.classList.toggle('later', i >= count);
      row.classList.toggle('current', i === count - 1);
    });
    onStep(count, { highlight: count > 0, animate });
  }

  $('step-reset').addEventListener('click', () => { state.reset(); update(); });
  $('step-back').addEventListener('click', () => { state.back(); update(); });
  $('step-next').addEventListener('click', () => { state.next(); update(true); });
  $('step-slider').addEventListener('input', (e) => { state.goTo(e.target.valueAsNumber); update(); });
  $('step-play').addEventListener('click', () => {
    if (state.playing) {
      state.pause();
    } else {
      state.play();
      timer = setInterval(() => { state.tick(); update(true); }, PLAY_MS);
    }
    update();
  });

  return {
    goTo(count) { state.goTo(count); update(); },
    stop() {
      state.pause();
      clearInterval(timer);
      timer = null;
      $('step-play').textContent = 'Play';
    },
    // Starts with the finished box, before any step is chosen.
    load(stepTexts, { start, done } = {}) {
      texts = stepTexts;
      words = { start, done };
      state = createStepState(texts.length);
      $('step-slider').max = texts.length;
      update();
      onStep(texts.length, { highlight: false, animate: false });
      [...$('items').children].forEach((row) => row.classList.remove('current'));
      $('step-text').textContent = done ?? `All ${texts.length} items loaded. Press Play to watch the loading order.`;
    },
  };
}
