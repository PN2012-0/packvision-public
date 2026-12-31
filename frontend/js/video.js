// The explainer video: chapters that jump to their place. The video itself is only loaded when someone plays it.
import { $, say } from './common.js';
import { startDemo } from './shell.js';

const video = $('film');
const chapters = [...document.querySelectorAll('.chapters button')];

function mark() {
  const now = chapters.findLast((b) => Number(b.value) <= video.currentTime + 0.05);
  for (const b of chapters) {
    if (b === now && (video.currentTime > 0 || !video.paused)) b.setAttribute('aria-current', 'true');
    else b.removeAttribute('aria-current');
  }
}

async function jump(seconds) {
  if (video.readyState === 0) {
    const ready = new Promise((resolve, reject) => {
      video.addEventListener('loadedmetadata', resolve, { once: true });
      video.addEventListener('error', () => reject(new Error('The video could not be loaded.')), { once: true });
    });
    video.preload = 'auto';
    video.load();
    await ready;
  }
  video.currentTime = seconds;
  await video.play().catch(() => {}); // the browser may want a press on the video's own play button
}

for (const b of chapters) {
  b.addEventListener('click', () => {
    video.scrollIntoView({ block: 'nearest' });
    jump(Number(b.value)).catch((e) => say('film-status', e.message, 'bad'));
  });
}
video.addEventListener('timeupdate', mark);
video.addEventListener('seeked', mark);
video.addEventListener('play', () => { say('film-status', ''); mark(); });
video.addEventListener('error', () => say('film-status', 'The video could not be loaded. Its words are below.', 'bad'));
$('demo-start').addEventListener('click', startDemo);
