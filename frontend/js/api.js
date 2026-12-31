// The only file that talks to the backend.
import { readCopy, saveCopy, setAside } from './device-copy.js';

const cookie = (name) => document.cookie.split('; ').find((c) => c.startsWith(`${name}=`))?.slice(name.length + 1);
// On the public website the data lasts in this browser ("device") or, for people who signed in, in their account.
export const online = cookie('packvision_online') === '1';
const DEVICE = 'device';
let place = cookie('packvision_place') || DEVICE;

// Tells the page how the data is kept: 'device', 'account', 'account-waiting' (not saved yet) or 'nowhere' (the browser refuses).
let storage = null;
const storageListeners = [];
export const onStorage = (listener) => { storageListeners.push(listener); if (storage) listener(storage); };
function tellStorage(state) {
  if (state === storage) return;
  storage = state;
  storageListeners.forEach((f) => f(state));
}

let returning = null;
// The website forgets visitors after a while. Send it the copy from this browser again, once for all waiting requests.
function sendCopy() {
  returning ??= (async () => {
    const copy = await readCopy().catch(() => { tellStorage('nowhere'); return null; });
    const response = await fetch('/api/workspace', {
      method: 'PUT', body: copy?.text ?? '',
      headers: { 'Content-Type': 'text/plain', 'X-PackVision-Place': place, 'X-PackVision-Revision': String(copy?.revision ?? 0) },
    });
    const body = await response.json().catch(() => null);
    if (!response.ok) throw new Error(body?.error?.message ?? `The backend answered ${response.status}.`);
    if (body.left_out && copy) await setAside(copy).catch(() => {});
  })().finally(() => { returning = null; });
  return returning;
}

let newest = 0; // the highest number the website reported
let saved = null; // the number of the copy in this browser
let saving = false;
async function keepCopy(revision) {
  newest = Math.max(newest, revision);
  if (saving) return;
  saving = true;
  try {
    saved ??= (await readCopy())?.revision ?? 0;
    while (newest > saved) {
      const wanted = newest;
      const response = await fetch('/api/workspace', { headers: { 'X-PackVision-Place': place } });
      if (!response.ok) return; // the next request tries again
      const copied = Number(response.headers.get('X-PackVision-Copy'));
      await saveCopy(copied, await response.text());
      if (saved === 0) navigator.storage?.persist?.().catch(() => {}); // asks the browser not to clean it up
      saved = copied;
      if (copied < wanted) newest = copied; // the website restarted meanwhile and counts from an earlier copy
    }
    tellStorage('device');
  } catch (e) {
    if (!(e instanceof TypeError)) tellStorage('nowhere'); // TypeError: the connection was lost, not the storage
  } finally {
    saving = false;
  }
}

// The page came with a note that the website has no data of this visitor, so the first request can send it along.
let copyNeeded = online && place === DEVICE && cookie('packvision_copy') === 'needed';

async function call(path, options = {}, again = true) {
  if (copyNeeded && path !== '/health' && !path.startsWith('/account')) {
    await sendCopy();
    copyNeeded = false;
  }
  let response;
  try {
    response = await fetch(`/api${path}`, online ? { ...options, headers: { ...options.headers, 'X-PackVision-Place': place } } : options);
  } catch {
    throw new Error('The backend is not reachable.');
  }
  if (!online) return response;
  if (response.status === 409 && again && (await response.clone().json().catch(() => null))?.error?.code === 'COPY_NEEDED') {
    await sendCopy();
    return call(path, options, false);
  }
  const revision = response.headers.get('X-PackVision-Revision');
  const inAccount = response.headers.get('X-PackVision-Saved');
  if (revision !== null) keepCopy(Number(revision)); // in the background; the next page catches up if this one closes
  if (inAccount) tellStorage(inAccount === 'yes' ? 'account' : 'account-waiting');
  return response;
}

async function request(path, options) {
  const response = await call(path, options);
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    throw Object.assign(new Error(body?.error?.message ?? `The backend answered ${response.status}.`), { code: body?.error?.code });
  }
  return body;
}

export const getAccount = () => request('/account');
export const signOut = () => post('/account/sign-out', {});
export const deleteAccount = () => request('/account', { method: 'DELETE' });
// Without `create`, someone who has no account yet gets an error with the code NO_ACCOUNT.
export async function signIn(credential, create) {
  const found = await post('/account/google', { credential, create });
  place = cookie('packvision_place') || DEVICE; // from now on this page belongs to the account
  return found;
}
// The copy in this browser, if it holds anything.
export const deviceCopy = () => readCopy().then((copy) => (copy?.text.trim() ? copy : null)).catch(() => null);
export const copyToAccount = (copy) => request('/workspace', { method: 'PUT', headers: { 'Content-Type': 'text/plain' }, body: copy.text });

export const getHealth = () => request('/health');
export const getProducts = () => request('/products');
export const getBoxes = () => request('/boxes');
export const getPlan = (id) => request(`/plans/${encodeURIComponent(id)}`);

const post = (path, body) => request(path, {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
});

export const addProduct = (product) => post('/products', product);
export const saveProduct = (product) => put(`/products/${encodeURIComponent(product.id)}`, product);
export const deleteProduct = (id) => request(`/products/${encodeURIComponent(id)}`, { method: 'DELETE' });
export const addBox = (box) => post('/boxes', box);
export const saveBox = (box) => put(`/boxes/${encodeURIComponent(box.id)}`, box);
export const deleteBox = (id) => request(`/boxes/${encodeURIComponent(id)}`, { method: 'DELETE' });
export const getOverview = () => request('/overview');
export const getJourney = (orderId) => request(`/orders/${encodeURIComponent(orderId)}/journey`);
export const getOrders = () => request('/orders');
export const addOrder = (order) => post('/orders', order);
export const saveOrder = (order) => put(`/orders/${encodeURIComponent(order.id)}`, order);
export const deleteOrder = (id) => request(`/orders/${encodeURIComponent(id)}`, { method: 'DELETE' });

// Starts packing and resolves with the finished plan's id.
export async function packOrder(orderId, onState, fragileApart = true) {
  let job = await post('/packing-jobs', { order_id: orderId, fragile_apart: fragileApart });
  while (job.state === 'queued' || job.state === 'running') {
    onState(job.state);
    await new Promise((resolve) => setTimeout(resolve, 300));
    job = await request(`/jobs/${encodeURIComponent(job.id)}`);
  }
  if (job.state === 'failed') throw new Error(job.error);
  return job.result_id;
}

export const getStandardBoxes = () => request('/standard-boxes');
export const recommend = (orderId) => post('/recommendations', { order_id: orderId });
export const getBusiness = () => request('/business');
export const getShipmentCheck = (loadId) => request(`/loads/${encodeURIComponent(loadId)}/shipment-check`);
export const completeShipment = (loadId) => post('/shipments', { load_id: loadId });
export const undoShipment = (id) => request(`/shipments/${encodeURIComponent(id)}`, { method: 'DELETE' });

export function measurePhoto(photo, corners) {
  const form = new FormData();
  form.append('image', photo, 'photo.jpg');
  if (corners) form.append('corners', JSON.stringify(corners));
  return request('/vision/measure', { method: 'POST', body: form });
}

// `place` is a box of a plan or a trip of a load: { kind, id, part }.
const workPath = ({ kind, id, part }) => (kind === 'box' ? `/plans/${encodeURIComponent(id)}/boxes/${part}` : `/loads/${encodeURIComponent(id)}/trips/${part}`);
export const getGuide = (place) => request(`${workPath(place)}/guide`);
export const finishLayer = (place, layer, done) => put(`${workPath(place)}/layers/${layer}`, { done });
export const getTripPhotos = (place) => request(`${workPath(place)}/photos`);
export const correctTrip = (place) => post(`${workPath(place)}/correction`, {});
export const getPhotoSetup = (id) => request(`/loads/${encodeURIComponent(id)}/photo-setup`);
export const savePhotoSetup = (setup) => put(`/loads/${encodeURIComponent(setup.id)}/photo-setup`, setup);
export const loadLabelsAddress = (id) => `/api/loads/${encodeURIComponent(id)}/labels`;

export function checkTripPhoto(place, layer, picture, source) {
  const form = new FormData();
  form.append('image', picture, 'photo.jpg');
  form.append('layer', layer);
  form.append('source', source);
  return request(`${workPath(place)}/photos`, { method: 'POST', body: form });
}

export async function practiceTripPhoto(place, layer, changes) {
  const response = await call(`${workPath(place)}/practice-photo`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ layer, changes }),
  });
  if (!response.ok) throw new Error((await response.json()).error.message);
  return response.blob();
}

export function readMarkers(blob) {
  const form = new FormData();
  form.append('image', blob, 'frame.jpg');
  return request('/vision/markers', { method: 'POST', body: form });
}

export const getJob = (id) => request(`/jobs/${encodeURIComponent(id)}`);
export const getExperiments = () => request('/experiments');
export const getExperiment = (id) => request(`/experiments/${encodeURIComponent(id)}`);
export const startExperiment = (preset) => post('/experiments', { preset });
export const stopExperiment = () => post('/experiments/stop', {});

const put = (path, body) => request(path, {
  method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
});
const planPath = (id) => `/plans/${encodeURIComponent(id)}`;

export const getPlans = () => request('/plans');
export const getScanSetup = (id) => request(`${planPath(id)}/scan-setup`);
export const saveScanSetup = (setup) => put(`${planPath(setup.id)}/scan-setup`, setup);
export const labelsAddress = (id) => `/api${planPath(id)}/labels`;
export const getScans = (id, box) => request(`${planPath(id)}/boxes/${box}/scans`);
export const clearScans = (id, box) => request(`${planPath(id)}/boxes/${box}/scans`, { method: 'DELETE' });
export const planRecovery = (id, box, body) => post(`${planPath(id)}/boxes/${box}/recovery`, body);
export const getRecovery = (id, box) => request(`${planPath(id)}/boxes/${box}/recovery`);

export function addScan(id, box, layer, picture, source) {
  const form = new FormData();
  form.append('image', picture, 'photo.jpg');
  form.append('layer', layer);
  form.append('source', source);
  return request(`${planPath(id)}/boxes/${box}/scans`, { method: 'POST', body: form });
}

// Resolves with a picture instead of JSON.
export async function simulatePhoto(id, box, layer, changes) {
  const response = await call(`${planPath(id)}/boxes/${box}/simulated-photo`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ layer, changes }),
  });
  if (!response.ok) throw new Error((await response.json()).error.message);
  return response.blob();
}

export const getVehicles = () => request('/vehicles');
export const addVehicle = (vehicle) => post('/vehicles', vehicle);
export const saveVehicle = (vehicle) => put(`/vehicles/${encodeURIComponent(vehicle.id)}`, vehicle);
export const deleteVehicle = (id) => request(`/vehicles/${encodeURIComponent(id)}`, { method: 'DELETE' });
export const getCostSettings = () => request('/cost-settings');
export const saveCostSettings = (settings) => put('/cost-settings', settings);
export const getLoads = () => request('/loads');
export const getLoad = (id) => request(`/loads/${encodeURIComponent(id)}`);
export const addLoad = (body) => post('/loads', body);
export const getStudies = () => request('/studies');
export const getStudy = (id) => request(`/studies/${encodeURIComponent(id)}`);
export const startStudy = (body) => post('/studies', body);
export const repeatStudy = (id) => post(`/studies/${encodeURIComponent(id)}/repeat`, {});
export const stopStudy = () => post('/studies/stop', {});

export const getPuzzles = () => request('/explore/challenge');
export const solvePuzzle = (puzzle, places) => post('/explore/challenge', { puzzle, places });
export const runResearchCase = (body) => post('/explore/case', body);
export const compareShipping = (body) => post('/explore/shipping', body);
