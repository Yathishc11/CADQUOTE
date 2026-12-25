import { useEffect, useState } from 'react';
import { AlertTriangle, Wrench } from 'lucide-react';
import type { ToolCoverageResponse, ToolLibraryResponse } from '@/types';
import { getToolCoverage, getToolLibrary } from '@/services/api';
import { Field, Input, Select } from '@/components/ui';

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
          <p className="border-b border-edge px-4 py-2 text-sm text-ink-muted">{result.count} tools, cheapest per minute first.</p>
          <table className="w-full text-sm">
            <thead className="text-left text-xs uppercase text-ink-muted">
              <tr><th className="px-4 py-2">Supplier</th><th>Series</th><th>Coating</th><th className="text-right">Price</th><th className="text-right">Life (min)</th><th className="text-right">Regrinds</th><th className="px-4 text-right">₹/min</th></tr>
            </thead>
            <tbody>
              {result.tools.map((t) => (
                <tr key={t.tool_id + t.iso_groups.join('')} className="border-t border-edge">
                  <td className="px-4 py-2">{t.supplier}</td>
                  <td>{t.series}{t.price_is_from_price ? <span className="ml-1 text-xs text-ink-muted">(from price)</span> : null}</td>
                  <td>{t.coating || '–'}</td>
                  <td className="text-right tabular-nums">{inr(t.price_inr / t.pack_qty)}</td>
                  <td className="text-right tabular-nums">{t.life_min}</td>
                  <td className="text-right tabular-nums">{t.regrinds}</td>
                  <td className="px-4 text-right font-medium tabular-nums">{t.cost_per_min.toFixed(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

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
