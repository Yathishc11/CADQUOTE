import { useEffect, useState } from 'react';
import { Wrench } from 'lucide-react';
import type { PricingResponse, ToolLibraryResponse, ToolStockItem } from '@/types';
import { getToolLibrary, getToolStock } from '@/services/api';
import { Select } from '@/components/ui';

const inr = (v: number) => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 2 }).format(v);

interface Line {
  selection_key?: string;
  kind: string;
  diameter_mm: number;
  thread?: string;
  minutes?: number;
  cost_inr?: number;
  basis?: string;
  tool_id?: string;
  charged_inr?: number;
}

interface Props {
  pricing: PricingResponse | null | undefined;
  selections: Record<string, string>;
  onChange: (next: Record<string, string>) => void;
}

const keyOf = (l: Line) => l.selection_key ?? `${l.kind}:${Number(l.diameter_mm)}${l.thread ? ':' + l.thread.toUpperCase() : ''}`;

function ToolRow({ line, material, selected, quantity, onPick }: { line: Line; material: string; selected?: string; quantity: number; onPick: (id: string) => void }) {
  const [lib, setLib] = useState<ToolLibraryResponse | null>(null);
  const [failed, setFailed] = useState(false);
  const [stock, setStock] = useState<ToolStockItem[]>([]);
  useEffect(() => { getToolStock().then(setStock).catch(() => setStock([])); }, [selected]);

  useEffect(() => {
    let live = true;
    setFailed(false);
    getToolLibrary({ kind: line.kind, diameter_mm: Number(line.diameter_mm), material: material || undefined, thread: line.thread || undefined })
      .then((r) => live && setLib(r))
      .catch(() => live && setFailed(true));
    return () => { live = false; };
  }, [line.kind, line.diameter_mm, line.thread, material]);

  const cost = line.cost_inr ?? line.charged_inr ?? 0;
  const noData = lib && !lib.found;
  const picked = lib?.tools.find((t) => t.tool_id === selected);

  return (
    <li className="rounded-lg border border-edge p-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="text-sm font-medium text-ink capitalize">{line.kind} Ø{Number(line.diameter_mm).toFixed(2).replace(/\.?0+$/, '')} mm</p>
        <p className="text-sm tabular-nums text-ink-muted">{Number(line.minutes ?? 0).toFixed(1)} min · {inr(cost)}/part</p>
      </div>
      {failed ? (
        <p className="mt-2 text-xs text-ink-muted">Tool library unavailable.</p>
      ) : noData ? (
        <p className="mt-2 text-xs text-amber-700">No data in the tool library for this size. Charged at the standard wear rate instead.</p>
      ) : (
        <>
          <Select
            aria-label={`Tool for ${line.kind} ${line.diameter_mm} mm`}
            className="mt-2"
            value={selected ?? ''}
            onChange={(e) => onPick(e.target.value)}
          >
            <option value="">Library average{lib ? ` (${lib.count} tools)` : ''}</option>
            {lib?.tools.map((t) => (
              <option key={t.tool_id + t.iso_groups.join('')} value={t.tool_id}>
                {t.supplier} · {t.series}{t.coating ? ` · ${t.coating}` : ''} · {inr(t.cost_per_min)}/min · {t.life_min} min life{t.regrinds ? ` · ${t.regrinds} regrinds` : ''}
              </option>
            ))}
          </Select>
          {picked && (() => {
            const held = stock.find((x) => x.tool_id === picked.tool_id && x.supplier === picked.supplier);
            if (!held || held.remaining_min === undefined) return null;
            const job = Number(line.minutes ?? 0) * quantity;  // minutes are per part; the order uses them for every part
            const short = Math.max(job - held.remaining_min, 0);
            return (
              <p className="mt-1 text-xs text-ink-muted">
                Your stock: {held.units_on_hand} on hand, {held.remaining_min} min of life left.
                {short > 0 ? ` This job needs ${job.toFixed(1)} min, so about ${short.toFixed(1)} min comes from a new tool.` : ` This job uses ${job.toFixed(1)} min of it.`}
              </p>
            );
          })()}
          {picked && (
            <p className="mt-1 text-xs text-ink-muted">
              Priced from {inr(picked.price_inr / picked.pack_qty)} each, {picked.life_min} min per grind
              {picked.regrinds ? `, reground ${picked.regrinds}×` : ', not reground'}.
              {picked.status !== 'verified' ? ' Life and regrinds are assumed.' : ''}
              {picked.price_is_from_price ? ' Listed "from" price; larger sizes cost more.' : ''}
            </p>
          )}
        </>
      )}
    </li>
  );
}

/** Lets a shop swap the tool behind each cutting operation; the price recalculates from that tool's price, life and regrinds. */
export default function ToolPicker({ pricing, selections, onChange }: Props) {
  const tooling = (pricing?.pricing_explanation as Record<string, any> | undefined)?.tooling;
  const list = tooling?.tool_list ?? tooling?.tool_list_preview;
  const lines: Line[] = [...(list?.lines ?? []), ...(list?.unpriced ?? [])];
  const material = (pricing?.material as any)?.category ?? (pricing?.material as any)?.name ?? '';
  const materialKey = String(material).toLowerCase().includes('alum') ? 'aluminum'
    : String(material).toLowerCase().includes('stainless') ? 'stainless'
    : String(material).toLowerCase().includes('titan') ? 'titanium'
    : String(material).toLowerCase().includes('brass') ? 'brass'
    : String(material).toLowerCase().includes('plastic') ? 'plastic'
    : 'steel';

  if (!pricing || lines.length === 0) {
    return null;
  }

  const seen = new Set<string>();
  const unique = lines.filter((l) => { const k = keyOf(l); if (seen.has(k)) return false; seen.add(k); return true; });

  return (
    <section className="rounded-xl border border-edge bg-surface p-5 shadow-sm">
      <h2 className="flex items-center gap-2 text-base font-semibold text-ink"><Wrench className="h-4 w-4" />Tools</h2>
      <p className="mt-0.5 text-sm text-ink-muted">Pick a tool for any operation. The price follows that tool's cost, life and regrind limit. Leave it on average to use the typical cost across suppliers.</p>
      <ul className="mt-4 space-y-2">
        {unique.map((l) => {
          const k = keyOf(l);
          return (
            <ToolRow
              key={k}
              line={l}
              material={materialKey}
              quantity={Math.max(Number((pricing as any).quantity) || 1, 1)}
              selected={selections[k]}
              onPick={(id) => {
                const next = { ...selections };
                if (id) next[k] = id; else delete next[k];
                onChange(next);
              }}
            />
          );
        })}
      </ul>
    </section>
  );
}
