// Completing a shipment, with a warning first if something in it was never checked. Used wherever the button is.
import * as api from './api.js';
import { ask, element, plural } from './common.js';
import { SHOWN, problemOf, sortParts, summaryOf } from './shipment-state.js';

const LEAVING = 'The used boxes will be taken out of your stock. You can undo this on Home.';

function row(part) {
  const li = element('li');
  const link = element('a', part.kind === 'trip' ? `Loading of ${part.name}` : part.name);
  link.href = `guide.html#${part.id}/${part.part}`;
  link.addEventListener('click', () => link.closest('dialog').close()); // the same page may only change its address
  li.append(link, element('span', problemOf(part), part.problem === 'mistakes' ? 'bad' : 'unsure'));
  if (part.order_name) li.append(element('small', part.order_name));
  return li;
}

function warning(check) {
  const parts = sortParts(check.unchecked);
  const list = element('ul', '', 'unchecked');
  list.append(...parts.slice(0, SHOWN).map(row));
  if (parts.length > SHOWN) list.append(element('li', `and ${parts.length - SHOWN} more`, 'quiet'));
  return [
    element('h2', 'Not everything was checked'), element('p', summaryOf(check)), list,
    ...(check.typed_boxes ? [element('p', `${plural(check.typed_boxes, 'box was', 'boxes were')} entered by hand, so PackVision cannot check what is inside.`, 'quiet')] : []),
    element('p', `Open one to check it, or complete the shipment as it is. ${LEAVING}`),
  ];
}

// Resolves with true when the shipment was completed.
export async function shipLoad(loadId) {
  const check = await api.getShipmentCheck(loadId);
  const sure = check.unchecked.length
    ? await ask(warning(check), 'Complete anyway', 'Go back')
    : await ask(`Has the vehicle left? ${LEAVING}`, 'Complete shipment', 'Not yet');
  if (!sure) return false;
  await api.completeShipment(loadId);
  return true;
}
