// Tabs: <div class="tabs"><button data-panel="id">…</button></div>, with each panel anywhere on the page.
const buttons = () => [...document.querySelectorAll('.tabs [data-panel]')];

export function showTab(panel) {
  for (const b of buttons()) {
    const on = b.dataset.panel === panel;
    b.setAttribute('aria-selected', on);
    b.tabIndex = on ? 0 : -1;
    document.getElementById(b.dataset.panel).hidden = !on;
  }
}

export const currentTab = () => buttons().find((b) => b.getAttribute('aria-selected') === 'true')?.dataset.panel;

// Turns tabs on or off. If the open one is turned off, the first tab opens.
export function enableTabs(panels, on) {
  for (const b of buttons()) if (panels.includes(b.dataset.panel)) b.disabled = !on;
  if (!on && panels.includes(currentTab())) showTab(buttons()[0].dataset.panel);
}

export function setupTabs(onShow = () => {}) {
  for (const b of buttons()) {
    b.type = 'button';
    b.setAttribute('role', 'tab');
    b.setAttribute('aria-controls', b.dataset.panel);
    b.parentElement.setAttribute('role', 'tablist');
    document.getElementById(b.dataset.panel).setAttribute('role', 'tabpanel');
    b.addEventListener('click', () => { showTab(b.dataset.panel); onShow(b.dataset.panel); });
    b.addEventListener('keydown', (event) => {
      const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
      if (!step) return;
      const open = buttons().filter((x) => !x.disabled);
      const next = open[(open.indexOf(b) + step + open.length) % open.length];
      next.focus();
      next.click();
    });
  }
  showTab(buttons()[0].dataset.panel);
}
