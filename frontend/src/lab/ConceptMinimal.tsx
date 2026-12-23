import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { LabSwitcher, Reveal, ScopedCss, SimBadge, inr, useFonts, useLabMeta, usePrefersReducedMotion, useSectionProgress } from './labKit';
import { QTYS, VERIFIED, lookup } from './labData';

const INK = '#1B1A17';
const PAPER = '#F4EFE6';
const BRICK = '#A63D2F';
const MUTED = '#6B665C';

const CSS = `
.fb{background:${PAPER};color:${INK};font-family:'Inter',system-ui,sans-serif;line-height:1.6;overflow-x:clip}
.fb a{color:inherit}
.fb-serif{font-family:'Instrument Serif',Georgia,serif;font-weight:400}
.fb-mono{font-family:'IBM Plex Mono',ui-monospace,monospace}
.fb-link{position:relative;text-decoration:none;padding-bottom:2px;background:linear-gradient(currentColor,currentColor) 0 100%/0 1px no-repeat;transition:background-size .35s}
.fb-link:hover,.fb-link:focus-visible{background-size:100% 1px}
.fb-line{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:16px;width:100%;text-align:left;background:none;border:0;border-bottom:1px solid #D8D0C0;padding:14px 4px;font:inherit;color:inherit;cursor:pointer;transition:background .2s,padding .25s}
.fb-line:hover,.fb-line:focus-visible,.fb-line[aria-expanded=true]{background:rgba(166,61,47,.06);padding-left:14px}
.fb-note{grid-column:1/-1;font-size:14px;color:${MUTED};max-width:46ch;overflow:hidden;max-height:0;transition:max-height .35s ease}
.fb-line[aria-expanded=true] .fb-note{max-height:120px;margin-top:6px}
.fb-hero{display:grid;grid-template-columns:minmax(0,7fr) minmax(0,5fr);gap:64px;align-items:center;max-width:1240px;margin:0 auto;padding:72px 32px 96px}
.fb-pr{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:48px}
.fb-pt{cursor:pointer;transition:r .2s}
.fb-plan{display:grid;grid-template-columns:minmax(0,3fr) minmax(0,3fr) minmax(0,5fr);gap:20px;padding:22px 0;border-top:1px solid #D8D0C0;align-items:baseline}
@media(max-width:860px){.fb-plan{grid-template-columns:1fr;gap:6px}.fb-hero{grid-template-columns:1fr;gap:40px;padding:48px 24px 72px}.fb-pr{grid-template-columns:1fr;gap:32px}}
@media(prefers-reduced-motion:no-preference){html{scroll-behavior:smooth}}
`;

const MANIFESTO = 'The number is the easy part. The hard part is being able to defend it: to a buyer, to an auditor, to yourself at the end of the month.'.split(' ');

const LINES = [
  { name: 'Stock', key: 'stock' as const, note: 'Billet weight at your ₹/kg, less scrap credit. A lot minimum applies once per order, plus a small saw-cut charge per part.' },
  { name: 'Machining', key: 'machining' as const, note: 'Material removal, features such as holes, finishing passes and setups, at your own machine rate (₹700/hr here).' },
  { name: 'Finish and inspection', key: 'fi' as const, note: 'As machined adds nothing. Standard visual inspection is ₹15 a piece. Other finishes and inspection levels add their own line.' },
  { name: 'Overheads, risk and margin', key: 'om' as const, note: 'Overheads, risk and margin are shown, not buried. Each one is a setting you control.' },
];

export default function ConceptMinimal() {
  useLabMeta('B · Minimalist Powerhouse');
  useFonts('https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=Inter:wght@400;500;600&family=IBM+Plex+Mono:wght@400;500&display=swap');
  const reduced = usePrefersReducedMotion();
  const [open, setOpen] = useState<string | null>('stock');
  const [qIdx, setQIdx] = useState(3);
  const [manRef, p] = useSectionProgress<HTMLElement>();

  const one = useMemo(() => lookup('al6061', 'asm', 1), []);
  const values: Record<string, number> = { stock: one.stock, machining: one.machining, fi: one.finish + one.inspection, om: one.overheadAndMargin };
  const curve = useMemo(() => QTYS.map((q) => ({ q, unit: lookup('al6061', 'asm', q).unit })), []);
  const maxUnit = curve[0].unit;
  const active = curve[qIdx];

  // Chart geometry
  const W = 560;
  const H = 260;
  const px = (i: number) => 56 + (i * (W - 96)) / (curve.length - 1);
  const py = (v: number) => 24 + (1 - v / maxUnit) * (H - 64);
  const path = curve.map((c, i) => `${i === 0 ? 'M' : 'L'}${px(i)} ${py(c.unit)}`).join(' ');

  return (
    <div className="fb">
      <ScopedCss css={CSS} />
      <header style={{ borderBottom: '1px solid #D8D0C0' }}>
        <nav aria-label="Primary" style={{ maxWidth: 1240, margin: '0 auto', padding: '22px 32px', display: 'flex', alignItems: 'baseline', gap: 28, flexWrap: 'wrap' }}>
          <a href="#top" className="fb-serif" style={{ fontSize: 28, textDecoration: 'none', marginRight: 'auto' }}>ForgeQuote</a>
          <a href="#method" className="fb-link" style={{ fontSize: 14 }}>Method</a>
          <a href="#curve" className="fb-link" style={{ fontSize: 14 }}>Quantity</a>
          <a href="#plans" className="fb-link" style={{ fontSize: 14 }}>Plans</a>
          <Link to="/login" className="fb-link" style={{ fontSize: 14 }}>Sign in</Link>
        </nav>
      </header>

      <main id="top">
        <section className="fb-hero">
          <div>
            <p className="fb-mono" style={{ margin: 0, fontSize: 12, letterSpacing: '0.14em', color: BRICK }}>QUOTING FOR CNC JOB SHOPS</p>
            <h1 className="fb-serif" style={{ margin: '20px 0 0', fontSize: 'clamp(52px, 8.4vw, 124px)', lineHeight: 0.96, letterSpacing: '-0.02em' }}>
              A quote should <em style={{ color: BRICK }}>show its working.</em>
            </h1>
            <p style={{ margin: '28px 0 0', fontSize: 'clamp(17px, 1.6vw, 21px)', maxWidth: 520, color: '#3F3B33' }}>
              Upload the CAD file. ForgeQuote measures the part, prices it on your own rates, and sends your customer one link to accept.
            </p>
            <div style={{ marginTop: 32, display: 'flex', gap: 28, flexWrap: 'wrap', alignItems: 'center' }}>
              <Link to="/signup" style={{ display: 'inline-flex', alignItems: 'center', minHeight: 48, padding: '0 26px', background: INK, color: PAPER, textDecoration: 'none', fontWeight: 500, borderRadius: 2 }}>Start with the sample part</Link>
              <a href="#method" className="fb-link" style={{ fontWeight: 500 }}>See the working →</a>
            </div>
          </div>

          <figure style={{ margin: 0, background: '#FBF8F2', border: `1px solid ${INK}`, padding: '28px 28px 20px' }}>
            <figcaption className="fb-mono" style={{ fontSize: 11, letterSpacing: '0.12em', color: MUTED, display: 'flex', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
              <span>QUOTATION · SAMPLE L-BRACKET × 1</span>
              <span>ALUMINIUM 6061 · AS MACHINED</span>
            </figcaption>
            <p className="fb-serif" style={{ margin: '14px 0 2px', fontSize: 'clamp(54px, 6vw, 84px)', lineHeight: 1 }}>{inr(one.unit, 2)}</p>
            <p style={{ margin: '0 0 14px', fontSize: 13, color: MUTED }}>before GST · select a line to read its working</p>
            <div>
              {LINES.map((l) => (
                <button key={l.key} className="fb-line" aria-expanded={open === l.key} onClick={() => setOpen(open === l.key ? null : l.key)}>
                  <span style={{ fontWeight: 500 }}>{l.name}</span>
                  <span className="fb-mono" style={{ fontSize: 14 }}>{inr(values[l.key], 2)}</span>
                  <span className="fb-note">{l.note}</span>
                </button>
              ))}
            </div>
            <div style={{ marginTop: 14 }}><SimBadge>Measured on the real engine</SimBadge></div>
          </figure>
        </section>

        <section ref={manRef} aria-label="Manifesto" style={{ height: reduced ? 'auto' : '220svh', borderTop: '1px solid #D8D0C0', borderBottom: '1px solid #D8D0C0' }}>
          <div style={{ position: reduced ? 'static' : 'sticky', top: 0, minHeight: '100svh', display: 'grid', alignItems: 'center', maxWidth: 1240, margin: '0 auto', padding: '64px 32px' }}>
            <p className="fb-serif" style={{ margin: 0, fontSize: 'clamp(34px, 5.6vw, 82px)', lineHeight: 1.06, letterSpacing: '-0.015em', maxWidth: 1000 }}>
              {MANIFESTO.map((w, i) => {
                const lit = reduced || p * (MANIFESTO.length + 6) > i;
                return (
                  <span key={i} style={{ color: lit ? INK : '#C9C1B1', transition: 'color .3s' }}>
                    {w}{' '}
                  </span>
                );
              })}
            </p>
          </div>
        </section>

        <section id="method" style={{ maxWidth: 1240, margin: '0 auto', padding: '110px 32px' }}>
          <Reveal>
            <p className="fb-mono" style={{ margin: 0, fontSize: 12, letterSpacing: '0.14em', color: BRICK }}>THREE PRINCIPLES</p>
          </Reveal>
          <div className="fb-pr" style={{ marginTop: 36 }}>
            {[
              ['i.', 'Measured', 'Geometry is read from the exact file. Holes, walls and setups are counted, not estimated.'],
              ['ii.', 'Yours', 'The rates are the shop’s own. Nothing is quietly swapped for a marketplace average.'],
              ['iii.', 'Final', 'A customer’s answer is recorded once. It cannot be overwritten by a second click.'],
            ].map(([n, t, d], i) => (
              <Reveal key={t} delay={i * 110}>
                <div style={{ borderTop: `2px solid ${INK}`, paddingTop: 18 }}>
                  <p className="fb-serif" style={{ margin: 0, fontSize: 56, fontStyle: 'italic', color: BRICK, lineHeight: 1 }}>{n}</p>
                  <h2 className="fb-serif" style={{ margin: '10px 0 8px', fontSize: 40, lineHeight: 1.05 }}>{t}</h2>
                  <p style={{ margin: 0, color: '#3F3B33' }}>{d}</p>
                </div>
              </Reveal>
            ))}
          </div>
        </section>

        <section id="curve" style={{ background: '#EBE4D6', borderTop: '1px solid #D8D0C0', borderBottom: '1px solid #D8D0C0' }}>
          <div style={{ maxWidth: 1240, margin: '0 auto', padding: '100px 32px', display: 'flex', gap: 64, flexWrap: 'wrap', alignItems: 'center' }}>
            <div style={{ flex: '1 1 340px', minWidth: 0 }}>
              <Reveal>
                <p className="fb-mono" style={{ margin: 0, fontSize: 12, letterSpacing: '0.14em', color: BRICK }}>QUANTITY</p>
                <h2 className="fb-serif" style={{ margin: '14px 0 0', fontSize: 'clamp(38px, 5vw, 64px)', lineHeight: 1.02 }}>What an order of {active.q} does to the price of one.</h2>
                <p style={{ margin: '18px 0 0', color: '#3F3B33', maxWidth: 440 }}>Setup, programming and the material minimum are charged once per order. The more you make, the less each piece carries.</p>
                <p className="fb-serif" style={{ margin: '26px 0 0', fontSize: 72, lineHeight: 1 }} aria-live="polite">{inr(active.unit, 2)}</p>
                <p style={{ margin: 0, fontSize: 13, color: MUTED }}>per piece, before GST · order total {inr(active.unit * active.q, 0)}</p>
                <div style={{ marginTop: 14 }}><SimBadge>Measured on the real engine</SimBadge></div>
              </Reveal>
            </div>
            <div style={{ flex: '1 1 440px', minWidth: 0 }}>
              <svg viewBox={`0 0 ${W} ${H}`} role="group" aria-label="Price per piece by order quantity" style={{ width: '100%', height: 'auto', display: 'block' }}>
                {[0, 0.5, 1].map((t) => (
                  <line key={t} x1="40" x2={W - 24} y1={py(maxUnit * t)} y2={py(maxUnit * t)} stroke="#D2C9B6" strokeWidth="1" />
                ))}
                <path d={path} fill="none" stroke={INK} strokeWidth="2" />
                {curve.map((c, i) => (
                  <g key={c.q}>
                    <circle
                      className="fb-pt"
                      cx={px(i)}
                      cy={py(c.unit)}
                      r={i === qIdx ? 11 : 7}
                      fill={i === qIdx ? BRICK : PAPER}
                      stroke={i === qIdx ? BRICK : INK}
                      strokeWidth="2"
                      tabIndex={0}
                      role="button"
                      aria-label={`${c.q} pieces: ${inr(c.unit, 2)} each`}
                      aria-pressed={i === qIdx}
                      onClick={() => setQIdx(i)}
                      onMouseEnter={() => setQIdx(i)}
                      onFocus={() => setQIdx(i)}
                    />
                    <text x={px(i)} y={H - 14} textAnchor="middle" fontSize="13" fill={MUTED} fontFamily="IBM Plex Mono, monospace">{c.q}</text>
                  </g>
                ))}
              </svg>
            </div>
          </div>
        </section>

        <section id="plans" style={{ maxWidth: 1240, margin: '0 auto', padding: '110px 32px 40px' }}>
          <p className="fb-mono" style={{ margin: 0, fontSize: 12, letterSpacing: '0.14em', color: BRICK }}>PLANS</p>
          <div style={{ marginTop: 20 }}>
            {VERIFIED.plans.map((pl) => (
              <div key={pl.name} className="fb-plan">
                <h3 className="fb-serif" style={{ margin: 0, fontSize: 36 }}>{pl.name}</h3>
                <p className="fb-mono" style={{ margin: 0 }}>{pl.price}</p>
                <p style={{ margin: 0, color: '#3F3B33' }}>{pl.note}</p>
              </div>
            ))}
            <div style={{ borderTop: '1px solid #D8D0C0' }} />
          </div>
        </section>

        <section style={{ maxWidth: 1240, margin: '0 auto', padding: '80px 32px 150px' }}>
          <Reveal>
            <Link to="/signup" className="fb-serif fb-link" style={{ fontSize: 'clamp(48px, 9vw, 140px)', lineHeight: 1, letterSpacing: '-0.02em', display: 'inline-block' }}>
              Start with the sample part&nbsp;→
            </Link>
          </Reveal>
        </section>
      </main>
      <LabSwitcher current="minimal" />
    </div>
  );
}
