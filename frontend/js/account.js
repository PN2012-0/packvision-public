// Optional accounts with Google on the public website: log in, sign up, sign out, and a line that says where the data is kept.
import * as api from './api.js';
import { ask, element } from './common.js';
import { icon } from './icons.js';

const GOOGLE = 'https://accounts.google.com/gsi/client';
const NOTES = {
  device: 'Your data is saved in this browser.',
  account: 'Your data is saved in your account.',
  'account-waiting': 'Your last change is not in your account yet. Keep this page open and try again.',
  nowhere: 'This browser does not let PackVision save anything, so your data is temporary.',
};
let found = null; // one question to the website per page

// Remembered choices, such as the last order, belong to whoever used this page before.
function startAgain() {
  try {
    Object.keys(localStorage).filter((k) => k.startsWith('packvision.')).forEach((k) => localStorage.removeItem(k));
  } catch { /* nothing was remembered */ }
  location.href = 'index.html';
}

const loadGoogle = () => new Promise((resolve, reject) => {
  if (window.google?.accounts?.id) return resolve();
  const script = Object.assign(document.createElement('script'), { src: GOOGLE, async: true });
  script.addEventListener('load', resolve);
  script.addEventListener('error', () => { script.remove(); reject(new Error('Google cannot be reached. An ad blocker may be stopping it.')); });
  return document.head.append(script);
});

// The look of the account parts, for the website only.
const styles = new Promise((resolve) => {
  const link = Object.assign(document.createElement('link'), { rel: 'stylesheet', href: 'css/account.css' });
  link.addEventListener('load', resolve);
  link.addEventListener('error', resolve); // it works without
  if (api.online) document.head.append(link);
});

const WORDS = {
  login: {
    title: 'Welcome back', text: 'Log in to open your saved products, orders and plans.', google: 'signin_with',
    other: ['New to PackVision?', 'Create an account', 'signup'],
  },
  signup: {
    title: 'Create your account', text: 'Free, and it takes a few seconds with Google.', google: 'signup_with',
    points: ['Your data is saved online', 'Open it on your computer, tablet or phone', 'No new password to remember'],
    other: ['Already have an account?', 'Log in', 'login'],
  },
};

function button(label, className, action) {
  const b = element('button', label, className);
  b.type = 'button';
  b.addEventListener('click', action);
  return b;
}

function openWindow(label) {
  const box = element('dialog', '', 'account-window');
  box.setAttribute('aria-label', label);
  const close = button('', 'account-close', () => box.close());
  close.append(icon('close'));
  close.setAttribute('aria-label', 'Close');
  box.append(close);
  box.addEventListener('click', (e) => { if (e.target === box) box.close(); }); // a click beside the window
  box.addEventListener('close', () => box.remove());
  document.body.append(box);
  box.showModal();
  return box;
}

async function enter(credential, create, box) {
  const { empty } = await api.signIn(credential, create);
  const copy = empty ? await api.deviceCopy() : null;
  box.close();
  if (copy && await ask('Your account is still empty. Copy the products, orders and plans from this browser into it?',
    'Copy to my account', 'Start empty', 'primary')) {
    try {
      await api.copyToAccount(copy);
    } catch (e) {
      await ask(`You are logged in, but your data was not copied: ${e.message} It is still in this browser.`, 'OK', 'Close', 'primary');
    }
  }
  startAgain();
}

function openSignIn({ client_id, nonce }, first) {
  const box = openWindow('Log in or sign up');
  const main = element('div');
  box.append(main);
  let mode = first;
  let draws = 0;

  function draw() {
    const words = WORDS[mode];
    const now = ++draws; // Google may answer after the person switched to the other form
    const mark = element('div', '', 'account-mark');
    mark.append(icon('box'));
    const place = element('div', '', 'account-google');
    place.append(element('span', 'Loading Google…'));
    const status = element('p', '', 'account-status');
    status.setAttribute('role', 'status');
    const other = element('p', `${words.other[0]} `, 'account-other');
    other.append(button(words.other[1], 'account-link', () => { mode = words.other[2]; draw(); }));
    const small = element('p', 'You can also use PackVision without an account. ', 'account-small');
    const privacy = element('a', 'What is stored');
    privacy.href = 'privacy.html';
    small.append(privacy);
    const points = element('ul', '', 'account-points');
    points.append(...(words.points ?? []).map((text) => {
      const point = element('li');
      point.append(icon('check'), element('span', text));
      return point;
    }));
    main.replaceChildren(mark, element('h2', words.title), element('p', words.text, 'account-lead'),
      ...(words.points ? [points] : []), place, status, other, small);

    const say = (text, bad = false) => { status.textContent = text; status.classList.toggle('bad', bad); };
    const attempt = async (credential, create) => {
      say(create ? 'Creating your account…' : 'Logging in…');
      place.classList.add('busy');
      try {
        await enter(credential, create, box);
      } catch (e) {
        place.classList.remove('busy');
        say(e.message, e.code !== 'NO_ACCOUNT');
        if (e.code === 'NO_ACCOUNT') status.append(button('Create it now', 'account-link', () => attempt(credential, true)));
      }
    };
    loadGoogle().then(() => {
      if (now !== draws || !box.open) return;
      window.google.accounts.id.initialize({
        client_id, nonce, callback: ({ credential }) => { if (now === draws) attempt(credential, mode === 'signup'); },
      });
      place.replaceChildren();
      window.google.accounts.id.renderButton(place, {
        theme: 'outline', size: 'large', text: words.google, logo_alignment: 'center', width: Math.min(320, place.clientWidth),
      });
    }).catch((e) => { if (now === draws) { place.replaceChildren(); say(e.message, true); } });
  }
  draw();
}

const initials = (name) => name.split(/\s+/).filter(Boolean).map((w) => [...w][0]).filter((_, n, all) => n === 0 || n === all.length - 1)
  .join('').toUpperCase();

function openAccount({ name, email }) {
  const box = openWindow('Your account');
  const status = element('p', '', 'account-status bad');
  status.setAttribute('role', 'status');
  const attempt = (action) => async () => { try { await action(); } catch (e) { status.textContent = e.message; } };
  box.append(element('span', initials(name), 'account-face large'), element('h2', name), element('p', email, 'account-lead'),
    button('Sign out', 'primary account-wide', attempt(leave)), status,
    button('Delete account', 'account-link danger-link', attempt(async () => {
      if (!await ask('Delete your account and everything saved in it? This cannot be undone.', 'Delete account', 'Keep it')) return;
      await api.deleteAccount();
      startAgain();
    })));
}

async function leave() {
  await api.signOut();
  startAgain();
}

export function drawAccount(side) {
  const host = element('div', '', 'account');
  const who = element('div');
  const note = element('p', NOTES.device, 'health-note');
  note.setAttribute('role', 'status');
  const privacy = element('a', 'Privacy');
  privacy.href = 'privacy.html';
  const last = element('p', '', 'health-note');
  last.append(privacy);
  host.append(who, note, last);
  side.append(host);
  api.onStorage((state) => { note.textContent = NOTES[state]; host.classList.toggle('warn', !['device', 'account'].includes(state)); });
  const attempt = (action) => async () => {
    try { await action(); } catch (e) { note.textContent = e.message; host.classList.add('warn'); }
  };
  found ??= api.getAccount();
  Promise.all([found, styles]).then(([info]) => {
    if (info.account) {
      const me = button('', 'account-me', () => openAccount(info.account));
      const names = element('span', '', 'account-names');
      names.append(element('strong', info.account.name), element('small', info.account.email));
      me.append(element('span', initials(info.account.name), 'account-face'), names);
      me.title = 'Your account';
      who.append(me, button('Sign out', 'account-button', attempt(leave)));
    } else if (info.available) {
      const row = element('div', '', 'account-row');
      row.append(button('Log in', 'account-button', () => openSignIn(info, 'login')),
        button('Sign up', 'account-button filled', () => openSignIn(info, 'signup')));
      who.append(row);
    }
  }).catch(() => { found = null; });
}
