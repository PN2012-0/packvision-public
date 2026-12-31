// Loads the 3D view (viewer-3d.js and the large three.js library) after the rest of the page, so that nobody waits for it.
let file = null;
const load = () => (file ??= import('./viewer-3d.js'));
// Fetched in a quiet moment, or sooner if there is something to draw.
if (document.querySelector('.stage')) addEventListener('load', () => setTimeout(() => load().catch(() => { file = null; }), 2500));

// Same use as createViewer in viewer-3d.js. Until that is ready, the latest picture and what followed it are kept.
export function createViewer(host, onPick = null) {
  const note = Object.assign(document.createElement('p'), { className: 'view-note', textContent: 'Loading the 3D view…' });
  note.setAttribute('role', 'status');
  host.append(note);
  let viewer = null;
  let waiting = [];
  load().then((module) => {
    viewer = module.createViewer(host, onPick);
    waiting.forEach(([name, args]) => viewer[name](...args));
    note.remove();
  }).catch((e) => {
    file = null;
    note.textContent = `The 3D view could not be shown. ${e.message}`;
    note.classList.add('bad');
  });
  const call = (name, startsAgain = false) => (...args) => {
    if (viewer) return viewer[name](...args);
    // Earlier pictures may be of something that is gone. With keepView, the one before still decides where to stand.
    if (startsAgain && !args.at(-1)?.keepView) waiting = [];
    waiting.push([name, args]);
  };
  return { show: call('show', true), showState: call('showState', true), setStep: call('setStep'), mark: call('mark') };
}
