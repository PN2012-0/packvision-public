// A table with a form for adding, changing and deleting one kind of record.
import { $, ask, element, guard, reveal, say, table } from './common.js';

// `prefix` names the elements on the page: <prefix>-table, -form, -title, -new, -delete and -status.
export function setupRecords({ prefix, word, columns, toForm, fromForm, list, add, save, remove, onChange = () => {} }) {
  const form = $(`${prefix}-form`);
  const status = `${prefix}-status`;
  let records = [];
  let chosen = null;

  function choose(record) {
    chosen = record;
    form.reset();
    if (record) {
      for (const [name, value] of Object.entries(toForm(record))) {
        const field = form.elements[name];
        if (field.type === 'checkbox') field.checked = value;
        else field.value = value;
        if (field.tagName === 'SELECT') field.dispatchEvent(new Event('change'));
      }
    }
    $(`${prefix}-title`).textContent = record ? `Edit ${record.name}` : `New ${word}`;
    $(`${prefix}-save`).textContent = record ? 'Save changes' : `Add ${word}`;
    $(`${prefix}-delete`).hidden = $(`${prefix}-new`).hidden = !record;
    [...$(`${prefix}-table`).querySelectorAll('tbody tr')].forEach((tr, i) => tr.classList.toggle('chosen', records[i].id === record?.id));
  }

  async function refresh(id) {
    records = await list();
    table(`${prefix}-table`, columns, records);
    [...$(`${prefix}-table`).querySelectorAll('tbody tr')].forEach((tr, i) => {
      const button = element('button', records[i].name, 'plain');
      button.type = 'button';
      button.title = `Edit ${records[i].name}`;
      button.addEventListener('click', () => { say(status, ''); choose(records[i]); reveal($(`${prefix}-title`)); });
      tr.cells[0].replaceChildren(button);
    });
    if ($(`${prefix}-empty`)) $(`${prefix}-empty`).hidden = records.length > 0;
    $(`${prefix}-table`).hidden = !records.length;
    choose(records.find((r) => r.id === id) ?? null);
  }

  form.addEventListener('submit', guard(status, async (event) => {
    event.preventDefault();
    const record = fromForm(form.elements, chosen, records);
    const done = await (chosen ? save(record) : add(record));
    const wasNew = !chosen;
    await refresh(wasNew ? null : done.id);
    await onChange();
    say(status, `${done.name} was ${wasNew ? 'added' : 'saved'}.`, 'ok');
  }));
  $(`${prefix}-new`).addEventListener('click', () => { say(status, ''); choose(null); });
  $(`${prefix}-delete`).addEventListener('click', guard(status, async () => {
    const { id, name } = chosen;
    if (!await ask(`Delete “${name}”? This cannot be undone. Plans you already made keep their own copy.`, `Delete ${word}`, 'Cancel')) return;
    await remove(id);
    await refresh();
    await onChange();
    say(status, `${name} was deleted.`, 'ok');
  }));
  return { refresh };
}
