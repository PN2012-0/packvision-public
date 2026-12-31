// The lasting copy of a signed-out visitor's data, in this browser (IndexedDB). It is one text and a number that only goes up.
const [DATABASE, TABLE, KEY] = ['packvision', 'copies', 'data'];

async function use(mode, work) {
  const db = await new Promise((resolve, reject) => {
    const opening = indexedDB.open(DATABASE, 1);
    opening.onupgradeneeded = () => opening.result.createObjectStore(TABLE);
    opening.onsuccess = () => resolve(opening.result);
    opening.onerror = () => reject(opening.error);
  });
  try {
    return await new Promise((resolve, reject) => {
      const change = db.transaction(TABLE, mode);
      let result;
      work(change.objectStore(TABLE), (value) => { result = value; });
      change.oncomplete = () => resolve(result);
      change.onabort = () => reject(change.error);
      change.onerror = () => reject(change.error);
    });
  } finally {
    db.close();
  }
}

// { revision, text }, or null if nothing was saved in this browser yet.
export const readCopy = () => use('readonly', (table, done) => {
  const found = table.get(KEY);
  found.onsuccess = () => done(found.result ?? null);
});

// Two open tabs may save at the same time. The newer copy wins.
export const saveCopy = (revision, text) => use('readwrite', (table) => {
  const found = table.get(KEY);
  found.onsuccess = () => { if (!(found.result?.revision >= revision)) table.put({ revision, text }, KEY); };
});

// Some records could not be read by a newer PackVision: keep the text as it was, so that nothing is lost for good.
export const setAside = (copy) => use('readwrite', (table) => { table.put(copy, `set-aside-${copy.revision}`); });
