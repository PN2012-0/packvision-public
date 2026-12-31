// The guided demo: what to do on the real pages, and what to say. It runs on example data, apart from the business's own.
export const STAGES = [
  { page: 'products.html', title: 'Create an order',
    steps: 'Press “New order”, name it, add 2 books, 2 mugs, 1 lamp and 1 cable kit, then press “Save order”.',
    say: 'A business lists what a customer ordered. Each product has its own size, weight and shape, typed in or measured from photos.' },
  { page: 'packing.html', title: 'Find the right box',
    steps: 'Press “Recommend a standard box”. Then press “Pack with my boxes” and look at each box.',
    say: 'First we see which common box size suits the order. Then PackVision uses the boxes the business owns. The mugs are fragile, so they get their own box.' },
  { page: 'packing.html', title: 'Follow the packing instructions',
    steps: 'Turn the 3D view, then press “Packing instructions”. Go through the layers and press “Layer done”.',
    say: 'A new employee can follow this: which item, where, which way up, and what to check before the next layer.' },
  { page: 'transport.html', title: 'Load the vehicle',
    steps: 'Choose the orders, or enter how many boxes there are. Press “Arrange the boxes”, then “Loading instructions”.',
    say: 'Each order has its own colour, and its boxes always travel together. What each box can carry is calculated, and a separate program checks the result.' },
  { page: 'transport.html', title: 'Check a layer with a photo',
    steps: 'In the loading instructions open layer 1 and “Check this layer with a photo”. Choose a mistake and press “Practice photo”, then “How do I correct it?”.',
    say: 'This is optional. PackVision reads the printed labels in the photo, finds the mistake and says how to fix it. When it cannot be sure, it says so.' },
  { page: 'transport.html', title: 'Complete the shipment',
    steps: 'Press “Complete shipment”. PackVision lists what nobody has checked yet. Press “Complete anyway”, then open Home.',
    say: 'PackVision warns before an unchecked shipment leaves, and a practice photo does not count as a check. The used boxes leave the stock, and the figures on Home come only from completed shipments.' },
  { page: 'analytics.html', title: 'Compare the cost',
    steps: 'Press “Run comparison” for your order.',
    say: 'Box counts and times are measured. Costs are estimates from prices we entered, and the page says which is which.' },
];

export const clampStage = (n) => Math.max(0, Math.min(STAGES.length - 1, Math.round(n) || 0));
