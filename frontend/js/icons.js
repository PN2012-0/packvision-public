// One icon set for every page. Icons are decoration: the text beside them carries the meaning.
const PATHS = {
  dashboard: 'M4 4h7v7H4zM13 4h7v4h-7zM13 10h7v10h-7zM4 13h7v7H4z',
  orders: 'M6 3h12v18H6zM9 8h6M9 12h6M9 16h4',
  box: 'M12 3l8 4.5v9L12 21l-8-4.5v-9zM4 7.5l8 4.5 8-4.5M12 12v9',
  scan: 'M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4M8 8h8v8H8z',
  recover: 'M20 11a8 8 0 1 0-2.3 6.3M20 5v6h-6',
  truck: 'M2 6h12v11H2zM14 10h4l4 4v3h-8M7 20a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM18 20a2 2 0 1 0 0-4 2 2 0 0 0 0 4z',
  chart: 'M4 4v16h16M8 16v-4M12 16V8M16 16v-6',
  tag: 'M4 4h8l8 8-8 8-8-8zM8 8v.5',
  boxes: 'M4 13h7v7H4zM13 13h7v7h-7zM8.500 4h7v7h-7z',
  check: 'M5 12.5l4.5 4.5L19 7.5',
  alert: 'M12 4l9 16H3zM12 10v4M12 17v.5',
  close: 'M6 6l12 12M18 6L6 18',
  people: 'M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM3 20v-1.5a5 5 0 0 1 5-5h2a5 5 0 0 1 5 5V20M16 4.5a3.5 3.5 0 0 1 0 6M18 14a5 5 0 0 1 3 4.5V20',
  idea: 'M9 18h6M10 21h4M12 3a6 6 0 0 0-3.500 10.900c.6.5 1 1.300 1 2.100h5c0-.8.4-1.600 1-2.100A6 6 0 0 0 12 3z',
  puzzle: 'M4 4h10v6H4zM4 13h6v7H4zM13 13h7v7h-7zM17 4h3v6h-3z',
  down: 'M6 9l6 6 6-6',
  play: 'M7 5l12 7-12 7z',
};

export function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('class', 'icon');
  svg.setAttribute('aria-hidden', 'true');
  const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  path.setAttribute('d', PATHS[name]);
  svg.append(path);
  return svg;
}
