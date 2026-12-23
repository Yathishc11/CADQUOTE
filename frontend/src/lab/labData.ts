/**
 * Real numbers for the homepage prototypes.
 *
 * Everything in PRICE_TABLE was measured on 23 Dec 2026 by calling the running
 * backend's /api/pricing for the built-in sample part (a 60 x 40 x 12 mm
 * L-bracket), 3-axis VMC at INR 700/hr, Standard Visual inspection, one call per
 * combination. The prototypes look these results up; they do not recompute
 * prices in the browser. Anything shown from this table is labelled as a
 * simulation of the real engine, not a live call.
 */

export const QTYS = [1, 10, 100, 500] as const;
export type Qty = (typeof QTYS)[number];

export interface LabMaterial {
  id: string;
  name: string;
  short: string;
  ratePerKg: number;
  /** Finishes the engine will price AND that exist for this material. */
  finishes: string[];
}

export interface LabFinish {
  id: string;
  name: string;
}

export const FINISHES: LabFinish[] = [
  { id: 'asm', name: 'As machined' },
  { id: 'anod', name: 'Anodized Type II (clear)' },
  { id: 'bead', name: 'Bead blasted' },
];

// The engine will happily price anodizing on stainless steel and brass, which is
// not a real process. The prototypes only offer sensible pairs.
export const MATERIALS: LabMaterial[] = [
  { id: 'al6061', name: 'Aluminium 6061-T6', short: 'Al 6061', ratePerKg: 320, finishes: ['asm', 'anod', 'bead'] },
  { id: 'al7075', name: 'Aluminium 7075-T6', short: 'Al 7075', ratePerKg: 520, finishes: ['asm', 'anod', 'bead'] },
  { id: 'ss304', name: 'Stainless steel 304', short: 'SS 304', ratePerKg: 260, finishes: ['asm', 'bead'] },
  { id: 'brass', name: 'Brass C360', short: 'Brass', ratePerKg: 620, finishes: ['asm', 'bead'] },
  { id: 'ti5', name: 'Titanium Grade 5', short: 'Ti Gr5', ratePerKg: 3500, finishes: ['asm', 'anod', 'bead'] },
];

// [stock, machining, finish, unit price, lead days] per quantity, all per piece, INR.
type Cell = [number, number, number, number, number];
const T: Record<string, Cell[]> = {
  'al6061/asm': [[170, 1810.54, 0, 3596.26, 1.5], [54.15, 476.92, 0, 984.1, 2], [54.15, 343.56, 0, 706.57, 10], [54.15, 331.7, 0, 635.71, 44.5]],
  'al6061/anod': [[170, 1810.54, 1440, 6191.35, 3.5], [54.15, 476.92, 144, 1243.61, 4], [54.15, 343.56, 14.4, 731.22, 12], [54.15, 331.7, 2.88, 640.28, 46.5]],
  'al6061/bead': [[170, 1810.54, 1182.2, 5726.76, 2.5], [54.15, 476.92, 192.2, 1330.46, 3], [54.15, 343.56, 93.2, 866.13, 11], [54.15, 331.7, 84.4, 769.55, 45.5]],
  'al7075/asm': [[270, 1810.65, 0, 3776.67, 1.5], [86.66, 476.93, 0, 1042.71, 2.5], [86.66, 343.56, 0, 762.23, 10], [86.66, 331.7, 0, 687.27, 44.5]],
  'al7075/anod': [[270, 1810.65, 1440, 6371.76, 3.5], [86.66, 476.93, 144, 1302.22, 4.5], [86.66, 343.56, 14.4, 786.89, 12], [86.66, 331.7, 2.88, 691.83, 46.5]],
  'al7075/bead': [[270, 1810.65, 1182.22, 5907.2, 2.5], [86.66, 476.93, 192.22, 1389.12, 3.5], [86.66, 343.56, 93.22, 921.83, 11], [86.66, 331.7, 84.42, 821.15, 45.5]],
  'ss304/asm': [[160, 2140.32, 0, 4172.55, 1.5], [114.58, 595.14, 0, 1306.06, 2], [114.58, 440.62, 0, 976.21, 10.5], [114.58, 426.88, 0, 882.5, 47]],
  'ss304/bead': [[160, 2140.32, 1183.37, 6305.17, 2.5], [114.58, 595.14, 193.37, 1654.54, 3], [114.58, 440.62, 94.37, 1137.78, 11.5], [114.58, 426.88, 85.57, 1018.21, 48]],
  'brass/asm': [[320, 1906.93, 0, 4040.28, 1.5], [288.34, 496.31, 0, 1441.09, 2], [288.34, 355.25, 0, 1127.54, 10], [288.34, 342.71, 0, 1024.57, 45]],
  'brass/bead': [[320, 1906.93, 1183.48, 6173.09, 2.5], [288.34, 496.31, 193.48, 1789.78, 3], [288.34, 355.25, 94.48, 1289.3, 11], [288.34, 342.71, 85.68, 1160.45, 46]],
  'ti5/asm': [[1760, 2433.03, 0, 7583.48, 2], [852.29, 755.91, 0, 2925.25, 3], [852.29, 588.2, 0, 2491.86, 11.5], [852.29, 573.29, 0, 2284.6, 50.5]],
  'ti5/anod': [[1760, 2433.03, 1440, 10178.57, 4], [852.29, 755.91, 144, 3184.76, 5], [852.29, 588.2, 14.4, 2516.51, 13.5], [852.29, 573.29, 2.88, 2289.17, 52.5]],
  'ti5/bead': [[1760, 2433.03, 1182.58, 9714.67, 3], [852.29, 755.91, 192.58, 3272.3, 4], [852.29, 588.2, 93.58, 2652.07, 12.5], [852.29, 573.29, 84.78, 2419.06, 51.5]],
};

/** Standard Visual inspection, per piece, in every measured row. */
export const INSPECTION = 15;

export interface PriceLine {
  stock: number;
  machining: number;
  finish: number;
  inspection: number;
  /** Everything the engine adds on top: overheads, risk, margin. Derived: unit minus the four lines. */
  overheadAndMargin: number;
  unit: number;
  total: number;
  leadDays: number;
}

export const lookup = (materialId: string, finishId: string, qty: Qty): PriceLine => {
  const rows = T[`${materialId}/${finishId}`] ?? T['al6061/asm'];
  const [stock, machining, finish, unit, leadDays] = rows[QTYS.indexOf(qty)];
  const direct = stock + machining + finish + INSPECTION;
  return {
    stock,
    machining,
    finish,
    inspection: INSPECTION,
    overheadAndMargin: Math.round((unit - direct) * 100) / 100,
    unit,
    total: Math.round(unit * qty * 100) / 100,
    leadDays,
  };
};

/** The sample part, as the engine measured it. */
export const SAMPLE_PART = {
  name: 'sample-l-bracket.stl',
  envelope: '60 × 40 × 12 mm',
  volumeCm3: 16.8,
  machine: '3-axis VMC at ₹700/hr',
};

/**
 * Plain facts about the product, each traceable to the repository. Used by the
 * investor page and anywhere a claim needs a source. Nothing here is a metric.
 */
export const VERIFIED = {
  plans: [
    { name: 'Starter', price: '₹0', note: 'The full flow on the built-in sample part' },
    { name: 'Professional', price: '₹1,999 / month', note: 'Unlimited STEP and STL, branded PDFs, customer records' },
    { name: 'Enterprise', price: 'Custom', note: 'Onboarding and tailored workflows' },
  ],
  source: 'frontend/src/content/plans.ts',
};

export const PLACEHOLDER = {
  market: 'Add a sourced figure for the number of CNC job shops you can serve, and where it comes from.',
  traction: 'Add verified numbers only: active shops, quotes issued, quote value, accepted-quote rate.',
  customers: 'Add named customers only with their written permission.',
  testimonial: 'Add a real quote from a real shop, with name and permission.',
  ask: 'Add the round, the amount and what it funds, if and when you are raising.',
  contact: 'Add a real contact address.',
};
