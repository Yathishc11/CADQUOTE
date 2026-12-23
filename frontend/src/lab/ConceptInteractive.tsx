import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { FINISHES, MATERIALS, QTYS, SAMPLE_PART, lookup, type Qty } from './labData';
import { LabSwitcher, Reveal, ScopedCss, SimBadge, inr, useFonts, useLabMeta } from './labKit';

const INK = '#0B1B3A';
const BLUE = '#2F5BFF';
const GREEN = '#0E8A5F';
const RED = '#C2362B';

const CSS = `
.fc{background:#EEF2F8;color:${INK};font-family:'Manrope',system-ui,sans-serif;line-height:1.55;overflow-x:clip}
.fc a{color:inherit}
.fc-mono{font-family:'Fira Code',ui-monospace,monospace}
.fc-chip{font:inherit;font-weight:700;font-size:15px;min-height:44px;padding:0 16px;border-radius:12px;border:2px solid #D3DBEA;background:#fff;color:${INK};cursor:pointer;transition:border-color .15s,background .15s,transform .15s}
.fc-chip:hover{border-color:${BLUE};transform:translateY(-1px)}
.fc-chip[aria-pressed=true]{border-color:${BLUE};background:#EAF0FF;color:#1B3DB8}
.fc-chip:disabled{opacity:.45;cursor:not-allowed;transform:none}
.fc-btn{display:inline-flex;align-items:center;justify-content:center;min-height:48px;padding:0 22px;border-radius:12px;border:0;font:inherit;font-weight:800;cursor:pointer;text-decoration:none;transition:transform .15s,box-shadow .15s}
.fc-btn:hover{transform:translateY(-1px)}
.fc-pri{background:${BLUE};color:#fff;box-shadow:0 10px 24px -12px ${BLUE}}
.fc-ghost{background:#fff;color:${INK};border:2px solid #D3DBEA}
.fc-btn:disabled{opacity:.45;cursor:not-allowed;transform:none}
.fc-step{flex:1 1 0;min-width:112px;min-height:56px;text-align:left;border:0;border-bottom:3px solid #D3DBEA;background:transparent;font:inherit;padding:8px 10px;cursor:pointer;color:#5A6B8C}
.fc-step[aria-selected=true]{border-color:${BLUE};color:${INK}}
.fc-step:disabled{opacity:.4;cursor:not-allowed}
.fc-win{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,340px);gap:0}
@media(max-width:900px){.fc-win{grid-template-columns:1fr}}
@keyframes fc-pop{from{transform:scale(.96);opacity:0}to{transform:none;opacity:1}}
@media(prefers-reduced-motion:no-preference){.fc-pop{animation:fc-pop .35s ease both}html{scroll-behavior:smooth}}
`;

type Status = 'draft' | 'sent' | 'accepted' | 'declined';

const STEPS = ['1 · Part', '2 · Job', '3 · Price', '4 · Send', '5 · Customer', '6 · Your desk'];

const CUSTOMERS = [
  { id: 'c1', name: 'Anita Rao', company: 'EK Motors' },
  { id: 'c2', name: 'Imran Shaikh', company: 'Shaikh Fabrication' },
];

const NOTES: Record<string, string> = {
  stock: 'Billet weight at your ₹/kg, less scrap credit. A lot minimum applies once per order.',
  machining: 'Removal, features, finishing passes and setups at your machine rate.',
  finish: 'The finish you chose. As machined adds nothing.',
  inspection: 'Standard visual inspection, per piece.',
  om: 'Overheads, risk and margin, shown rather than buried.',
};

function Bracket() {
  return (
    <svg viewBox="0 0 240 170" role="img" aria-label="Outline of the L-bracket sample part" style={{ width: '100%', maxWidth: 360, height: 'auto' }}>
      <path d="M30 140 H210 V92 H90 V20 H30 Z" fill="#DCE6FF" stroke={BLUE} strokeWidth="3" strokeLinejoin="round" />
      <path d="M30 20 L50 8 H110 L90 20 M210 92 L230 80 V128 L210 140" fill="none" stroke={BLUE} strokeWidth="2" opacity=".5" />
      <g stroke={INK} strokeWidth="1.2" fill="none" opacity=".7"><path d="M30 156 H210 M30 152 V160 M210 152 V160" /></g>
      <text x="120" y="167" textAnchor="middle" fontSize="11" fill={INK} fontFamily="Fira Code, monospace">60 mm</text>
    </svg>
  );
}

export default function ConceptInteractive() {
  useLabMeta('C · Interactive Product');
  useFonts('https://fonts.googleapis.com/css2?family=Manrope:wght@500;600;700;800&family=Fira+Code:wght@400;500&display=swap');
  const [step, setStep] = useState(0);
  const [customer, setCustomer] = useState<string | null>(null);
  const [materialId, setMaterialId] = useState('al6061');
  const [finishId, setFinishId] = useState('asm');
  const [qty, setQty] = useState<Qty>(10);
  const [status, setStatus] = useState<Status>('draft');
  const [note, setNote] = useState('');
  const [open, setOpen] = useState<string>('stock');
  const [copied, setCopied] = useState(false);

  const material = MATERIALS.find((m) => m.id === materialId) ?? MATERIALS[0];
  const finish = FINISHES.find((f) => f.id === finishId) ?? FINISHES[0];
  const cust = CUSTOMERS.find((c) => c.id === customer);
  const price = useMemo(() => lookup(materialId, finishId, qty), [materialId, finishId, qty]);
  const locked = status !== 'draft';
  const maxStep = status === 'draft' ? (customer ? 3 : 1) : 5;

  const lines: Array<[string, string, number]> = [
    ['stock', 'Stock', price.stock],
    ['machining', 'Machining', price.machining],
    ['finish', 'Finish', price.finish],
    ['inspection', 'Inspection', price.inspection],
    ['om', 'Overheads, risk, margin', price.overheadAndMargin],
  ];

  const reset = () => { setStep(0); setCustomer(null); setStatus('draft'); setNote(''); setCopied(false); };
  const pickMaterial = (id: string) => {
    setMaterialId(id);
    const m = MATERIALS.find((x) => x.id === id);
    if (m && !m.finishes.includes(finishId)) setFinishId('asm');
  };
  const next = () => setStep((s) => Math.min(s + 1, 5));
  const send = () => { setStatus('sent'); setStep(3); };

  const priceRail = (
    <aside style={{ background: INK, color: '#fff', padding: 24, display: 'flex', flexDirection: 'column', gap: 6 }} aria-label="Live price">
      <p className="fc-mono" style={{ margin: 0, fontSize: 12, letterSpacing: '0.1em', color: '#9FB4E8' }}>{qty} × L-BRACKET · {material.short.toUpperCase()}</p>
      <p style={{ margin: '6px 0 0', fontSize: 46, fontWeight: 800, letterSpacing: '-0.03em', lineHeight: 1 }} aria-live="polite">{inr(price.unit, 2)}</p>
      <p style={{ margin: 0, fontSize: 13, color: '#9FB4E8' }}>per piece, before GST</p>
      <div className="fc-mono" style={{ marginTop: 14, fontSize: 13 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', padding: '8px 0', borderTop: '1px solid #223463' }}><span>Order total</span><span>{inr(price.total, 0)}</span></div>
        <div style={{ display: 'flex', justifyContent: 'space-between', padding: '8px 0', borderTop: '1px solid #223463' }}><span>Lead time</span><span>{price.leadDays} days</span></div>
        <div style={{ display: 'flex', justifyContent: 'space-between', padding: '8px 0', borderTop: '1px solid #223463' }}><span>Customer</span><span>{cust ? cust.company : '—'}</span></div>
        <div style={{ display: 'flex', justifyContent: 'space-between', padding: '8px 0', borderTop: '1px solid #223463' }}>
          <span>Status</span>
          <span style={{ color: status === 'accepted' ? '#5BE3A8' : status === 'declined' ? '#FF8A80' : '#FFD27A', textTransform: 'uppercase' }}>{status}</span>
        </div>
      </div>
      <div style={{ marginTop: 'auto', paddingTop: 16 }}><SimBadge>Simulated from measured engine output</SimBadge></div>
    </aside>
  );

  return (
    <div className="fc">
      <ScopedCss css={CSS} />
      <nav aria-label="Primary" style={{ maxWidth: 1180, margin: '0 auto', padding: '20px 24px', display: 'flex', alignItems: 'center', gap: 24, flexWrap: 'wrap' }}>
        <a href="#top" style={{ fontWeight: 800, fontSize: 21, textDecoration: 'none', marginRight: 'auto' }}>ForgeQuote</a>
        <a href="#demo" style={{ textDecoration: 'none', fontWeight: 600 }}>Try it</a>
        <Link to="/login" style={{ textDecoration: 'none', fontWeight: 600 }}>Sign in</Link>
        <Link to="/signup" className="fc-btn fc-pri" style={{ minHeight: 42, padding: '0 18px' }}>Start free</Link>
      </nav>

      <main id="top">
        <section style={{ maxWidth: 1180, margin: '0 auto', padding: '40px 24px 28px' }}>
          <h1 style={{ margin: 0, fontSize: 'clamp(40px, 6.4vw, 88px)', lineHeight: 1, letterSpacing: '-0.04em', fontWeight: 800, maxWidth: 940 }}>
            Don’t read about quoting. <span style={{ color: BLUE }}>Quote the part.</span>
          </h1>
          <p style={{ margin: '20px 0 0', fontSize: 'clamp(17px, 1.7vw, 22px)', color: '#3C4E72', maxWidth: 640 }}>
            Six steps, from a CAD file to a customer’s “yes”. Everything below works, with no sign-up, using prices measured on the real engine.
          </p>
        </section>

        <section id="demo" aria-label="Interactive quote demo" style={{ maxWidth: 1180, margin: '0 auto', padding: '8px 24px 80px' }}>
          <div style={{ background: '#fff', borderRadius: 24, border: '1px solid #D3DBEA', boxShadow: '0 40px 80px -50px rgba(11,27,58,.55)', overflow: 'hidden' }}>
            <div role="tablist" aria-label="Quote steps" style={{ display: 'flex', flexWrap: 'wrap', gap: 4, padding: '8px 12px 0', background: '#F7F9FD', borderBottom: '1px solid #E3E9F4' }}>
              {STEPS.map((s, i) => (
                <button key={s} role="tab" aria-selected={step === i} disabled={i > maxStep} className="fc-step" onClick={() => setStep(i)}>
                  <span className="fc-mono" style={{ fontSize: 11 }}>{s.split(' · ')[0]}</span>
                  <br />
                  <span style={{ fontWeight: 800 }}>{s.split(' · ')[1]}</span>
                </button>
              ))}
            </div>

            <div className="fc-win">
              <div style={{ padding: 'clamp(20px, 3vw, 36px)', minHeight: 420 }} className="fc-pop" key={step}>
                {step === 0 && (
                  <div style={{ display: 'flex', gap: 28, flexWrap: 'wrap', alignItems: 'center' }}>
                    <div style={{ flex: '1 1 260px' }}><Bracket /></div>
                    <div style={{ flex: '1 1 280px' }}>
                      <h2 style={{ margin: 0, fontSize: 30, letterSpacing: '-0.02em' }}>{SAMPLE_PART.name}</h2>
                      <p className="fc-mono" style={{ margin: '10px 0 0', fontSize: 13, color: '#3C4E72' }}>
                        {SAMPLE_PART.envelope} · {SAMPLE_PART.volumeCm3} cm³ measured
                      </p>
                      <p style={{ margin: '14px 0 0', color: '#3C4E72' }}>In the real app you drop a STEP or STL file and the geometry is measured the same way. Here, the built-in sample part stands in.</p>
                      <button className="fc-btn fc-pri" style={{ marginTop: 18 }} onClick={next}>Use the sample part →</button>
                    </div>
                  </div>
                )}

                {step === 1 && (
                  <div>
                    <h2 style={{ margin: 0, fontSize: 28, letterSpacing: '-0.02em' }}>Who is it for, and what is it made of?</h2>
                    {locked && <p style={{ margin: '10px 0 0', color: RED, fontWeight: 700 }}>This quote has been sent, so the job is locked. Reset the demo to start again.</p>}
                    <p style={{ margin: '18px 0 8px', fontWeight: 800 }}>Customer first</p>
                    <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                      {CUSTOMERS.map((c) => (
                        <button key={c.id} className="fc-chip" aria-pressed={customer === c.id} disabled={locked} onClick={() => setCustomer(c.id)} style={{ textAlign: 'left', padding: '8px 16px' }}>
                          {c.name}<br /><span style={{ fontWeight: 500, fontSize: 13 }}>{c.company} · example</span>
                        </button>
                      ))}
                    </div>
                    <p style={{ margin: '22px 0 8px', fontWeight: 800 }}>Material</p>
                    <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                      {MATERIALS.map((m) => <button key={m.id} className="fc-chip" aria-pressed={materialId === m.id} disabled={locked} onClick={() => pickMaterial(m.id)}>{m.short}</button>)}
                    </div>
                    <p style={{ margin: '22px 0 8px', fontWeight: 800 }}>Finish</p>
                    <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                      {FINISHES.filter((f) => material.finishes.includes(f.id)).map((f) => <button key={f.id} className="fc-chip" aria-pressed={finishId === f.id} disabled={locked} onClick={() => setFinishId(f.id)}>{f.name}</button>)}
                    </div>
                    <p style={{ margin: '22px 0 8px', fontWeight: 800 }}>Quantity</p>
                    <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                      {QTYS.map((q) => <button key={q} className="fc-chip" aria-pressed={qty === q} disabled={locked} onClick={() => setQty(q)}>{q}</button>)}
                    </div>
                    <button className="fc-btn fc-pri" style={{ marginTop: 26 }} disabled={!customer} onClick={next}>{customer ? 'See the price →' : 'Choose a customer to continue'}</button>
                  </div>
                )}

                {step === 2 && (
                  <div>
                    <h2 style={{ margin: 0, fontSize: 28, letterSpacing: '-0.02em' }}>Every rupee, with its working.</h2>
                    <p style={{ margin: '8px 0 16px', color: '#3C4E72' }}>Select a line to read how it is built.</p>
                    {lines.map(([key, label, val]) => (
                      <div key={key} style={{ borderBottom: '1px solid #E3E9F4' }}>
                        <button onClick={() => setOpen(key)} aria-expanded={open === key} style={{ width: '100%', display: 'grid', gridTemplateColumns: 'minmax(0,1fr) 110px', gap: 14, alignItems: 'center', background: 'none', border: 0, font: 'inherit', color: 'inherit', padding: '12px 0', cursor: 'pointer', textAlign: 'left', minHeight: 48 }}>
                          <span>
                            <span style={{ fontWeight: 800 }}>{label}</span>
                            <span style={{ display: 'block', height: 8, borderRadius: 4, background: '#E8EEFA', marginTop: 6 }}>
                              <span style={{ display: 'block', height: 8, borderRadius: 4, background: key === 'om' ? '#8AA2F5' : BLUE, width: `${Math.max((val / price.unit) * 100, val > 0 ? 1.5 : 0)}%`, transition: 'width .5s ease' }} />
                            </span>
                          </span>
                          <span className="fc-mono" style={{ textAlign: 'right', fontSize: 14 }}>{inr(val, 2)}</span>
                        </button>
                        {open === key && <p className="fc-pop" style={{ margin: '0 0 12px', fontSize: 14, color: '#3C4E72', maxWidth: 520 }}>{NOTES[key]}</p>}
                      </div>
                    ))}
                    <button className="fc-btn fc-pri" style={{ marginTop: 22 }} onClick={next}>Prepare the quote →</button>
                  </div>
                )}

                {step === 3 && (
                  <div>
                    <h2 style={{ margin: 0, fontSize: 28, letterSpacing: '-0.02em' }}>One link to your customer.</h2>
                    <p style={{ margin: '8px 0 18px', color: '#3C4E72', maxWidth: 520 }}>The real app creates a private link. Your customer opens it without an account, sees the quote, and can accept or decline.</p>
                    <div className="fc-mono" style={{ border: '2px dashed #B8C6E6', borderRadius: 12, padding: '14px 16px', fontSize: 14, wordBreak: 'break-all' }}>app.example/q/demo-8f3kQ…</div>
                    <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginTop: 16 }}>
                      {status === 'draft' ? (
                        <button className="fc-btn fc-pri" onClick={send}>Create link and mark as sent</button>
                      ) : (
                        <>
                          <button className="fc-btn fc-ghost" onClick={() => { setCopied(true); }}>{copied ? 'Copied (simulated)' : 'Copy link'}</button>
                          <button className="fc-btn fc-pri" onClick={() => setStep(4)}>Open as the customer →</button>
                        </>
                      )}
                    </div>
                    {status !== 'draft' && <p style={{ margin: '14px 0 0', color: GREEN, fontWeight: 800 }}>✓ Sent. The quote is now with {cust?.name ?? 'the customer'}.</p>}
                  </div>
                )}

                {step === 4 && (
                  <div style={{ display: 'flex', justifyContent: 'center' }}>
                    <div style={{ width: 'min(100%, 340px)', border: `10px solid ${INK}`, borderRadius: 36, overflow: 'hidden', background: '#fff' }}>
                      <div style={{ padding: '18px 18px 8px' }}>
                        <p style={{ margin: 0, fontWeight: 800, fontSize: 17 }}>Your supplier</p>
                        <p style={{ margin: '2px 0 0', fontSize: 13, color: '#5A6B8C' }}>Quote for {cust?.name}, {cust?.company}</p>
                      </div>
                      <div style={{ padding: '6px 18px', fontSize: 14 }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', padding: '8px 0', borderBottom: '1px solid #E3E9F4' }}><span>L-bracket × {qty}<br /><span style={{ fontSize: 12, color: '#5A6B8C' }}>{material.name} · {finish.name}</span></span><span className="fc-mono">{inr(price.total, 0)}</span></div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', padding: '8px 0', fontWeight: 800 }}><span>Total, before GST</span><span className="fc-mono">{inr(price.total, 0)}</span></div>
                        <p style={{ margin: '0 0 8px', fontSize: 12, color: '#5A6B8C' }}>Valid 14 days · lead time {price.leadDays} days</p>
                      </div>
                      <div style={{ padding: '4px 18px 18px' }}>
                        {status === 'sent' ? (
                          <>
                            <label htmlFor="fc-note" style={{ fontSize: 12, color: '#5A6B8C' }}>Optional note to the supplier</label>
                            <input id="fc-note" value={note} onChange={(e) => setNote(e.target.value)} style={{ width: '100%', boxSizing: 'border-box', minHeight: 44, border: '2px solid #D3DBEA', borderRadius: 10, padding: '0 12px', font: 'inherit', margin: '4px 0 10px' }} />
                            <button className="fc-btn fc-pri" style={{ width: '100%' }} onClick={() => { setStatus('accepted'); }}>Accept quote</button>
                            <button className="fc-btn fc-ghost" style={{ width: '100%', marginTop: 8 }} onClick={() => setStatus('declined')}>Decline</button>
                          </>
                        ) : (
                          <p style={{ margin: 0, fontWeight: 800, color: status === 'accepted' ? GREEN : RED }} role="status">
                            {status === 'accepted' ? '✓ Accepted.' : 'Declined.'} Your response is recorded and final.
                          </p>
                        )}
                      </div>
                    </div>
                  </div>
                )}

                {step === 5 && (
                  <div>
                    <h2 style={{ margin: 0, fontSize: 28, letterSpacing: '-0.02em' }}>Back on your desk.</h2>
                    <p style={{ margin: '8px 0 18px', color: '#3C4E72' }}>The response shows up beside the quote. Nothing to chase.</p>
                    <div style={{ border: '1px solid #E3E9F4', borderRadius: 14, overflow: 'hidden' }}>
                      <div className="fc-mono" style={{ display: 'grid', gridTemplateColumns: 'minmax(0,2fr) minmax(0,2fr) minmax(0,1.4fr) minmax(0,1.4fr)', padding: '10px 14px', background: '#F7F9FD', fontSize: 11, color: '#5A6B8C' }}><span>QUOTE</span><span>CUSTOMER</span><span>TOTAL</span><span>STATUS</span></div>
                      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0,2fr) minmax(0,2fr) minmax(0,1.4fr) minmax(0,1.4fr)', padding: '14px', fontSize: 14, alignItems: 'center' }}>
                        <span className="fc-mono">QT-DEMO-0001</span>
                        <span>{cust?.name}</span>
                        <span className="fc-mono">{inr(price.total, 0)}</span>
                        <span style={{ fontWeight: 800, color: status === 'accepted' ? GREEN : status === 'declined' ? RED : '#9A6B00', textTransform: 'capitalize' }}>{status}</span>
                      </div>
                    </div>
                    {note && <p style={{ margin: '14px 0 0' }}>Customer note: “{note}”</p>}
                    <p style={{ margin: '14px 0 0', color: '#3C4E72' }}>An accepted or declined quote is final, so it can no longer be revised.</p>
                    <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginTop: 20 }}>
                      <Link to="/signup" className="fc-btn fc-pri">Do this with your own part</Link>
                      <button className="fc-btn fc-ghost" onClick={reset}>Reset the demo</button>
                    </div>
                  </div>
                )}
              </div>
              {priceRail}
            </div>
          </div>
        </section>

        <section style={{ maxWidth: 1180, margin: '0 auto', padding: '0 24px 140px' }}>
          <Reveal>
            <h2 style={{ margin: 0, fontSize: 'clamp(30px, 4.4vw, 56px)', letterSpacing: '-0.03em', lineHeight: 1.05, maxWidth: 780 }}>That was the whole job. The real app adds your own CAD files, your own rates and your own customers.</h2>
            <div style={{ marginTop: 26, display: 'flex', gap: 12, flexWrap: 'wrap' }}>
              <Link to="/signup" className="fc-btn fc-pri">Create your workspace</Link>
              <a href="#demo" className="fc-btn fc-ghost">Run the demo again</a>
            </div>
          </Reveal>
        </section>
      </main>
      <LabSwitcher current="interactive" />
    </div>
  );
}
