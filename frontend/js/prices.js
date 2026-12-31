// The form with assumed prices, used on two pages.
import * as api from './api.js';
import { $, guard, say } from './common.js';

const NAMES = ['filler_cents_per_litre', 'handling_cents_per_box', 'handling_cents_per_item'];

export async function setupPrices() {
  const fields = $('prices').elements;
  const settings = await api.getCostSettings();
  NAMES.forEach((n) => { fields[n].value = settings[n]; });
  $('prices').addEventListener('submit', guard('prices-status', async (event) => {
    event.preventDefault();
    await api.saveCostSettings({ id: 'costs', ...Object.fromEntries(NAMES.map((n) => [n, fields[n].valueAsNumber])) });
    say('prices-status', 'Saved. New results will use these prices. Saved results keep their own.', 'ok');
  }));
}
