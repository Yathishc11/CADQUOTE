import { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, Wrench } from 'lucide-react';
import type { LibraryTool, ToolCoverageResponse, ToolLibraryResponse, ToolStockItem } from '@/types';
import { getToolCoverage, getToolLibrary, getToolStock, removeToolStock, setToolStock } from '@/services/api';
import { Field, Input, Select } from '@/components/ui';

type SortKey = 'cost_per_min' | 'supplier' | 'price' | 'life' | 'total_life' | 'regrinds';
const KINDS = ['end mill', 'drill', 'reamer', 'tap', 'spot drill', 'boring bar', 'insert'];
const MATERIALS = [
  { v: '', l: 'Any material' }, { v: 'steel', l: 'Steel' }, { v: 'aluminum', l: 'Aluminium' },
  { v: 'stainless', l: 'Stainless' }, { v: 'titanium', l: 'Titanium' }, { v: 'brass', l: 'Brass' }, { v: 'plastic', l: 'Plastic' },
];
const inr = (v: number) => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 2 }).format(v);

/** Browse the tool library by tool type, size and material, and see where it has no data. */
export default function ToolLibraryPage() {
  const [kind, setKind] = useState('end mill');
  const [dia, setDia] = useState('12');
  const [material, setMaterial] = useState('');
  const [thread, setThread] = useState('');
  const [result, setResult] = useState<ToolLibraryResponse | null>(null);
  const [error, setError] = useState('');
  const [coverage, setCoverage] = useState<ToolCoverageResponse | null>(null);
  // Filters and sorting applied to the results already fetched for this size.
  const [supplierF, setSupplierF] = useState('');
  const [coatingF, setCoatingF] = useState('');
  const [lifeMin, setLifeMin] = useState('');
  const [lifeMax, setLifeMax] = useState('');
  const [priceMax, setPriceMax] = useState('');
  const [sortKey, setSortKey] = useState<SortKey>('cost_per_min');
  const [sortDir, setSortDir] = useState<1 | -1>(1);

  const suppliers = useMemo(() => Array.from(new Set((result?.tools ?? []).map((t) => t.supplier))).sort(), [result]);
  const coatings = useMemo(() => Array.from(new Set((result?.tools ?? []).map((t) => t.coating).filter(Boolean))).sort(), [result]);
  const rows = useMemo(() => {
    const lo = lifeMin === '' ? -Infinity : Number(lifeMin);
    const hi = lifeMax === '' ? Infinity : Number(lifeMax);
    const pm = priceMax === '' ? Infinity : Number(priceMax);
    const list = (result?.tools ?? []).filter((t) => {
      const total = t.total_life_min ?? t.life_min * (1 + t.regrinds);
      return (!supplierF || t.supplier === supplierF)
        && (!coatingF || t.coating === coatingF)
        && total >= lo && total <= hi
        && t.price_inr / t.pack_qty <= pm;
    });
    const val = (t: LibraryTool): number | string => {
      switch (sortKey) {
        case 'supplier': return t.supplier;
        case 'price': return t.price_inr / t.pack_qty;
        case 'life': return t.life_min;
        case 'total_life': return t.total_life_min ?? t.life_min * (1 + t.regrinds);
        case 'regrinds': return t.regrinds;
        default: return t.cost_per_min;
      }
    };
    return [...list].sort((a, b) => {
      const x = val(a), y = val(b);
      return (typeof x === 'string' ? x.localeCompare(String(y)) : Number(x) - Number(y)) * sortDir;
    });
  }, [result, supplierF, coatingF, lifeMin, lifeMax, priceMax, sortKey, sortDir]);

  const sortBy = (k: SortKey) => {
    if (k === sortKey) setSortDir((d) => (d === 1 ? -1 : 1));
    else { setSortKey(k); setSortDir(1); }
  };
  const arrow = (k: SortKey) => (k === sortKey ? (sortDir === 1 ? ' ▲' : ' ▼') : '');
  const filtersOn = !!(supplierF || coatingF || lifeMin || lifeMax || priceMax);

  const [stock, setStock] = useState<ToolStockItem[]>([]);
  const stockKey = (t: { tool_id: string; supplier: string }) => `${t.supplier}|${t.tool_id}`;
  const held = useMemo(() => new Set(stock.map(stockKey)), [stock]);
  useEffect(() => { getToolStock().then(setStock).catch(() => setStock([])); }, []);
  const addStock = (t: LibraryTool) => setToolStock({ tool_id: t.tool_id, supplier: t.supplier, units_on_hand: 1, restart_life: true }).then(setStock).catch(() => undefined);

  useEffect(() => {
    getToolCoverage().then(setCoverage).catch(() => setCoverage(null));
  }, []);

  useEffect(() => {
    const d = Number(dia);
    if (!Number.isFinite(d) || d <= 0) { setResult(null); return; }
    let live = true;
    const t = setTimeout(() => {
      setError('');
      getToolLibrary({ kind, diameter_mm: d, material: material || undefined, thread: thread || undefined })
        .then((r) => live && setResult(r))
        .catch((e) => live && setError(e?.message ?? 'Could not load the tool library.'));
    }, 250);
    return () => { live = false; clearTimeout(t); };
  }, [kind, dia, material, thread]);

  return (
    <div className="mx-auto max-w-5xl space-y-6 p-4 sm:p-6">
      <div>
        <h1 className="flex items-center gap-2 text-xl font-semibold text-ink"><Wrench className="h-5 w-5" />Tool library</h1>
        <p className="mt-1 text-sm text-ink-muted">Find tools by size. Cost per minute comes from each tool's price, life and regrinds. Prices are listed prices; life and regrinds are assumptions unless marked verified.</p>
      </div>

      <section className="grid gap-3 rounded-xl border border-edge bg-surface p-4 sm:grid-cols-4">
        <Field label="Tool">
          {(props) => <Select {...props} value={kind} onChange={(e) => setKind(e.target.value)}>
            {KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
          </Select>}
        </Field>
        <Field label="Diameter (mm)">
          {(props) => <Input {...props} type="number" min="0.1" step="0.1" value={dia} onChange={(e) => setDia(e.target.value)} />}
        </Field>
        <Field label="Material">
          {(props) => <Select {...props} value={material} onChange={(e) => setMaterial(e.target.value)}>
            {MATERIALS.map((m) => <option key={m.v} value={m.v}>{m.l}</option>)}
          </Select>}
        </Field>
        {kind === 'tap' && (
          <Field label="Thread">
            {(props) => <Input {...props} placeholder="M6" value={thread} onChange={(e) => setThread(e.target.value)} />}
          </Field>
        )}
      </section>

      {error && <p className="text-sm text-red-700">{error}</p>}

      {result && !result.found && (
        <div className="flex gap-3 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <p className="font-medium">{result.message}</p>
            {result.nearest && result.nearest.length > 0 && (
              <p className="mt-1">Nearest sizes we have: {result.nearest.map((n) => `Ø${n.diameter_mm} (${n.supplier})`).join(', ')}.</p>
            )}
          </div>
        </div>
      )}

      {result && result.found && (
        <section className="overflow-x-auto rounded-xl border border-edge bg-surface">
          <div className="grid gap-3 border-b border-edge p-4 sm:grid-cols-5">
            <Field label="Supplier">
              {(props) => <Select {...props} value={supplierF} onChange={(e) => setSupplierF(e.target.value)}>
                <option value="">All suppliers</option>
                {suppliers.map((x) => <option key={x} value={x}>{x}</option>)}
              </Select>}
            </Field>
            <Field label="Coating">
              {(props) => <Select {...props} value={coatingF} onChange={(e) => setCoatingF(e.target.value)}>
                <option value="">Any coating</option>
                {coatings.map((x) => <option key={x} value={x}>{x}</option>)}
              </Select>}
            </Field>
            <Field label="Total life min (min)" helper="Cutting minutes over all regrinds">
              {(props) => <Input {...props} type="number" min="0" value={lifeMin} onChange={(e) => setLifeMin(e.target.value)} />}
            </Field>
            <Field label="Total life max (min)">
              {(props) => <Input {...props} type="number" min="0" value={lifeMax} onChange={(e) => setLifeMax(e.target.value)} />}
            </Field>
            <Field label="Max price each (₹)">
              {(props) => <Input {...props} type="number" min="0" value={priceMax} onChange={(e) => setPriceMax(e.target.value)} />}
            </Field>
          </div>
          <p className="flex items-center justify-between border-b border-edge px-4 py-2 text-sm text-ink-muted">
            <span>{rows.length} of {result.count} tools. Click a column heading to sort.</span>
            {filtersOn && (
              <button type="button" className="text-brand-600 hover:underline" onClick={() => { setSupplierF(''); setCoatingF(''); setLifeMin(''); setLifeMax(''); setPriceMax(''); }}>Clear filters</button>
            )}
          </p>
          <table className="w-full text-sm">
            <thead className="text-left text-xs uppercase text-ink-muted">
              <tr>
                <th className="cursor-pointer px-4 py-2" onClick={() => sortBy('supplier')}>Supplier{arrow('supplier')}</th>
                <th>Series</th><th>Coating</th>
                <th className="cursor-pointer text-right" onClick={() => sortBy('price')}>Price{arrow('price')}</th>
                <th className="cursor-pointer text-right" onClick={() => sortBy('life')}>Life / grind (min){arrow('life')}</th>
                <th className="cursor-pointer text-right" onClick={() => sortBy('regrinds')}>Regrinds{arrow('regrinds')}</th>
                <th className="cursor-pointer text-right" onClick={() => sortBy('total_life')}>Total life (min){arrow('total_life')}</th>
                <th className="cursor-pointer text-right" onClick={() => sortBy('cost_per_min')}>₹/min{arrow('cost_per_min')}</th>
                <th className="px-4 text-right">My stock</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((t) => (
                <tr key={t.tool_id + t.iso_groups.join('')} className="border-t border-edge">
                  <td className="px-4 py-2">{t.supplier}</td>
                  <td>{t.series}{t.price_is_from_price ? <span className="ml-1 text-xs text-ink-muted">(from price)</span> : null}</td>
                  <td>{t.coating || '–'}</td>
                  <td className="text-right tabular-nums">{inr(t.price_inr / t.pack_qty)}</td>
                  <td className="text-right tabular-nums">{t.life_min}</td>
                  <td className="text-right tabular-nums">{t.regrinds}</td>
                  <td className="text-right tabular-nums">{t.total_life_min ?? Math.round(t.life_min * (1 + t.regrinds))}</td>
                  <td className="text-right font-medium tabular-nums">{t.cost_per_min.toFixed(2)}</td>
                  <td className="px-4 text-right">
                    {held.has(stockKey(t))
                      ? <span className="text-xs text-ink-muted">In stock</span>
                      : <button type="button" className="text-xs text-brand-600 hover:underline" onClick={() => addStock(t)}>Add</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}


      <section className="overflow-x-auto rounded-xl border border-edge bg-surface">
        <div className="border-b border-edge px-4 py-3">
          <h2 className="text-base font-semibold text-ink">My tool stock</h2>
          <p className="mt-0.5 text-sm text-ink-muted">Tools you hold and the cutting life left on each. Life used comes from the quotes you create, and is counted from when you last restarted the count. It does not change a quote's price; each quote is still charged its share of the tool's life.</p>
        </div>
        {stock.length === 0 ? (
          <p className="px-4 py-3 text-sm text-ink-muted">No tools in stock yet. Use Add in the table above to start tracking a tool.</p>
        ) : (
          <table className="w-full text-sm">
            <thead className="text-left text-xs uppercase text-ink-muted">
              <tr><th className="px-4 py-2">Tool</th><th className="text-right">Units</th><th className="text-right">Life used (min)</th><th className="text-right">Life left (min)</th><th className="text-right">Left on this grind</th><th className="text-right">To buy</th><th>Status</th><th className="px-4" /></tr>
            </thead>
            <tbody>
              {stock.map((t) => (
                <tr key={stockKey(t)} className="border-t border-edge">
                  <td className="px-4 py-2">{t.supplier} · {t.series ?? t.tool_id}{t.diameter_mm ? ` · Ø${t.diameter_mm}` : ''}{t.in_library ? '' : ' (no longer in library)'}</td>
                  <td className="text-right">
                    <input
                      aria-label={`Units of ${t.tool_id}`}
                      type="number" min={0} defaultValue={t.units_on_hand}
                      className="w-16 rounded border border-edge bg-surface px-2 py-1 text-right text-sm"
                      onBlur={(e) => {
                        const v = Math.max(0, Math.floor(Number(e.target.value) || 0));
                        if (v !== t.units_on_hand) setToolStock({ tool_id: t.tool_id, supplier: t.supplier, units_on_hand: v }).then(setStock).catch(() => undefined);
                      }}
                    />
                  </td>
                  <td className="text-right tabular-nums">{t.used_min}</td>
                  <td className="text-right tabular-nums">{t.remaining_min ?? '–'}</td>
                  <td className="text-right tabular-nums">{t.pending_this_grind_min ?? '–'}</td>
                  <td className="text-right tabular-nums">{t.units_to_buy ?? '–'}</td>
                  <td className={t.state === 'out' ? 'text-red-700' : t.state === 'low' ? 'text-amber-700' : 'text-ink-muted'}>{t.state === 'out' ? 'Out' : t.state === 'low' ? 'Low' : t.state ? 'OK' : '–'}</td>
                  <td className="px-4 text-right whitespace-nowrap">
                    <button type="button" className="mr-3 text-xs text-brand-600 hover:underline" title="New tools arrived: count life from now" onClick={() => setToolStock({ tool_id: t.tool_id, supplier: t.supplier, units_on_hand: t.units_on_hand, restart_life: true }).then(setStock).catch(() => undefined)}>Restart count</button>
                    <button type="button" className="text-xs text-red-700 hover:underline" onClick={() => removeToolStock(t.tool_id, t.supplier).then(setStock).catch(() => undefined)}>Remove</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {coverage && (
        <section className="rounded-xl border border-edge bg-surface p-4">
          <h2 className="text-base font-semibold text-ink">Where the library has no data</h2>
          {coverage.gap_count === 0 ? (
            <p className="mt-1 text-sm text-ink-muted">No gaps across {coverage.tools_in_library} tools.</p>
          ) : (
            <>
              <p className="mt-1 text-sm text-ink-muted">{coverage.gap_count} missing combinations ({coverage.tools_in_library} tools in the library). Those operations are charged at the standard wear rate.</p>
              <ul className="mt-3 flex flex-wrap gap-2 text-xs">
                {coverage.gaps.map((g, i) => (
                  <li key={i} className="rounded-md border border-edge px-2 py-1">{g.kind} · {g.material}{g.diameter_mm ? ` · Ø${g.diameter_mm}` : ''}</li>
                ))}
              </ul>
            </>
          )}
        </section>
      )}
    </div>
  );
}
