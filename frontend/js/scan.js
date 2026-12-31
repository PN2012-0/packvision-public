import { readMarkers } from './api.js';

const $ = (id) => document.getElementById(id);
const say = (text) => { $('markers').textContent = text; };

async function report(blob) {
  say('Reading markers…');
  try {
    const { markers } = await readMarkers(blob);
    say(markers.length ? `Found marker ${markers.map((m) => m.marker_id).join(', ')}.` : 'No markers found.');
  } catch (e) {
    say(e.message);
  }
}

// Wires the elements with these ids: a video, start and capture buttons, and a photo chooser.
export function createCamera({ video: videoId, start, capture, photo }, onPicture, onProblem) {
  const video = $(videoId);
  $(start).addEventListener('click', async () => {
    if (!navigator.mediaDevices) {
      onProblem('The browser allows the camera only at http://localhost or over https.');
      return;
    }
    try {
      video.srcObject = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 1920 }, height: { ideal: 1080 } },
      });
      await video.play();
      video.hidden = $(capture).hidden = false;
      $(start).hidden = true;
      onProblem('');
    } catch (e) {
      onProblem(`The camera could not start: ${e.message}`);
    }
  });
  $(capture).addEventListener('click', () => {
    const canvas = document.createElement('canvas');
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext('2d').drawImage(video, 0, 0);
    canvas.toBlob((blob) => onPicture(blob, 'camera'), 'image/jpeg', 0.95);
  });
  $(photo).addEventListener('change', (event) => {
    const [file] = event.target.files;
    if (file) onPicture(file, 'upload');
    event.target.value = '';
  });
}

// The small marker test: reads markers in any photo and saves nothing.
export function setupMarkerTest() {
  createCamera({ video: 'test-video', start: 'test-camera', capture: 'test-capture', photo: 'test-photo' }, report, say);
}
