import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { MATERIALS, PLACEHOLDER, QTYS, VERIFIED, lookup } from './labData';
import { LabSwitcher, Placeholder, Reveal, ScopedCss, SimBadge, inr, useFonts, useLabMeta } from './labKit';

const NAVY = '#0E1626';
const PANEL = '#152036';
const LINE = '#243352';
const TEXT = '#E8ECF4';
const MUTE = '#9AA7BE';
const MINT = '#7BD3A8';
const GOLD = '#F2C879';

const CSS = `
.fe{background:${NAVY};color:${TEXT};font-family:'Hanken Grotesk',system-ui,sans-serif;line-height:1.6;overflow-x:clip}
.fe a{color:inherit}
.fe-serif{font-family:'Newsreader',Georgia,serif;font-weight:400}
.fe-mono{font-family:'IBM Plex Mono',ui-monospace,monospace}
.fe-wrap{display:grid;grid-template-columns:200px minmax(0,1fr);gap:40px;max-width:1280px;margin:0 auto;padding:0 28px}
.fe-index{position:sticky;top:0;align-self:start;padding:96px 0 24px;height:100svh;box-sizing:border-box}
.fe-index a{display:flex;gap:10px;align-items:center;min-height:36px;color:${MUTE};text-decoration:none;font:500 12px 'IBM Plex Mono',monospace;letter-spacing:.06em;transition:color .15s}
.fe-index a:hover{color:${TEXT}}
.fe-index a[aria-current=true]{color:${MINT}}
.fe-index a[aria-current=true]::before{content:'';width:18px;height:2px;background:${MINT}}
.fe-sec{padding:96px 0 40px;border-top:1px solid ${LINE}}
.fe-card{background:${PANEL};border:1px solid ${LINE};border-radius:16px;padding:24px}
.fe-btn{display:inline-flex;align-items:center;min-height:48px;padding:0 24px;border-radius:10px;font-weight:700;text-decoration:none;border:1px solid ${LINE};background:transparent;color:${TEXT};cursor:pointer;font-family:inherit;font-size:15px;transition:transform .15s,border-color .15s}
.fe-btn:hover{transform:translateY(-1px);border-color:${MINT}}
.fe-pri{background:${MINT};color:#06231A;border-color:${MINT}}
.fe-chip{min-height:44px;padding:0 16px;border-radius:999px;border:1px solid ${LINE};background:transparent;color:${MUTE};font:600 14px 'Hanken Grotesk',sans-serif;cursor:pointer}
.fe-chip[aria-pressed=true]{background:${TEXT};color:${NAVY};border-color:${TEXT}}
.fe-in{min-height:48px;width:100%;box-sizing:border-box;background:${NAVY};color:${TEXT};border:1px solid ${LINE};border-radius:10px;padding:0 14px;font:500 16px 'IBM Plex Mono',monospace}
.fe-node{cursor:pointer}
.fe-node rect{transition:fill .15s,stroke .15s}
.fe-node:hover rect,.fe-node:focus-visible rect{stroke:${MINT}}
.fe-diff{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,2fr);gap:22px}
@media(max-width:960px){.fe-wrap{grid-template-columns:minmax(0,1fr);gap:0;padding:0 20px}.fe-index{display:none}}
@media(max-width:700px){.fe-diff{grid-template-columns:minmax(0,1fr);gap:10px}}
@media(prefers-reduced-motion:no-preference){html{scroll-behavior:smooth}}
`;

const SECTIONS = [
  ['thesis', 'THESIS'],
  ['problem', 'PROBLEM'],
  ['product', 'PRODUCT'],
  ['different', 'DIFFERENT'],
  ['market', 'MARKET'],
  ['scale', 'SCALE + MOAT'],
  ['model', 'BUSINESS MODEL'],
  ['traction', 'TRACTION'],
  ['next', 'NEXT'],
] as const;

const DIFF = [
  ['Exact geometry, not guesses', 'For STEP files the engine reads the true boundary surfaces: exact volume, hole diameters and depths, and the machining directions that set the number of setups.', 'backend/app/services/brep.py'],
  ['A price that can be explained', 'Every quote carries its full cost trace: stock, machining, setups, tooling, finish, inspection, margin. The screen, the PDF and the API read the same trace.', 'docs/PRICING_AND_DFM.md'],
  ['The shop’s own rates', 'Each shop keeps its own machine, material and finish catalog. One shop cannot see another shop’s rates.', 'backend/alembic/versions/…_0023_per_user_catalog.py'],
  ['Delivery and decision in one link', 'A private link shows the customer the quote and records one accept or decline. The answer is final.', 'backend/app/api/public.py'],
  ['Built for Indian shops', 'INR, GSTIN-aware CGST + SGST or IGST, HSN codes and the amount in words on the PDF.', 'backend/app/services/document.py'],
];

const ARCH = [
  { id: 'web', label: 'React app', x: 20, y: 20, d: 'A single-page app. Public pages (landing, customer quote link) and the signed-in workspace.' },
  { id: 'edge', label: 'nginx', x: 220, y: 20, d: 'The only public entry point. Serves the app, proxies the API, rate-limits and sets security headers.' },
  { id: 'api', label: 'FastAPI', x: 420, y: 20, d: 'Auth, files, quotes, customers, public links, billing and an admin API. Every resource is scoped to its owner.' },
  { id: 'pool', label: 'CAD worker pool', x: 420, y: 120, d: 'Geometry analysis (OpenCASCADE and trimesh) runs in separate worker processes, so one bad CAD file cannot take the site down.' },
  { id: 'db', label: 'PostgreSQL', x: 620, y: 20, d: 'Quotes, customers, catalogs and the cost trace. Schema changes ship as versioned migrations.' },
  { id: 'cache', label: 'Redis', x: 620, y: 120, d: 'Caches geometry results by file hash, so re-uploading the same part prices instantly. Degrades gracefully if it is down.' },
  { id: 'store', label: 'File storage', x: 220, y: 120, d: 'Local disk today, with an S3-compatible option in the code.' },
];

const BUILT = [
  'Instant itemized quotes from STEP and STL files',
  'Exact hole and setup detection for STEP',
  'DFM checks that carry a cost effect',
  'Branded PDF with GST breakup',
  'Share link with a final customer response',
  'Customer records and win-rate stats',
  'Per-shop rate catalogs',
  'Sign-in hardening, 2FA and an audit log',
];
const PLANNED = [
  'Online subscription payments (Razorpay is the intended gateway)',
  'Google sign-in',
  'A customer upload portal',
  'Toolpath-based finishing times for freeform surfaces',
  'Refitting pricing coefficients from recorded actual costs',
  'A pilot for true CAM cycle times on high-value quotes',
];

export default function ConceptInvestor() {
  useLabMeta('E · Investor Experience');
  useFonts('https://fonts.googleapis.com/css2?family=Newsreader:ital,wght@0,400;0,500;1,400&family=Hanken+Grotesk:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500&display=swap');
  const [active, setActive] = useState<string>('thesis');
  const [matId, setMatId] = useState('al6061');
  const [node, setNode] = useState('api');
  const [roadmap, setRoadmap] = useState(false);
  const [shops, setShops] = useState('');
  const [adopt, setAdopt] = useState('');
  const [price, setPrice] = useState('1999');

  // The current section is the last one whose top has passed 40% of the viewport.
  // Computed from scroll position, so short sections at the end still register.
  useEffect(() => {
    let frame = 0;
    const update = () => {
      const line = window.innerHeight * 0.4;
      let current: string = SECTIONS[0][0];
      for (const [id] of SECTIONS) {
        const el = document.getElementById(id);
        if (el && el.getBoundingClientRect().top <= line) current = id;
      }
      const atBottom = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4;
      setActive(atBottom ? SECTIONS[SECTIONS.length - 1][0] : current);
    };
    const onScroll = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(update);
    };
    update();
    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', onScroll);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener('scroll', onScroll);
      window.removeEventListener('resize', onScroll);
    };
  }, []);

  const rows = useMemo(() => QTYS.map((q) => ({ q, ...lookup(matId, 'asm', q) })), [matId]);
  const n = parseFloat(shops);
  const a = parseFloat(adopt);
  const pr = parseFloat(price);
  const valid = n > 0 && a > 0 && a <= 100 && pr > 0;
  const monthly = valid ? n * (a / 100) * pr : 0;
  const cur = ARCH.find((x) => x.id === node) ?? ARCH[2];

  return (
    <div className="fe">
      <ScopedCss css={CSS} />
      <header style={{ position: 'sticky', top: 0, zIndex: 40, background: 'rgba(14,22,38,.9)', backdropFilter: 'blur(8px)', borderBottom: `1px solid ${LINE}` }}>
        <nav aria-label="Primary" style={{ maxWidth: 1280, margin: '0 auto', padding: '14px 28px', display: 'flex', gap: 22, alignItems: 'center', flexWrap: 'wrap' }}>
          <a href="#thesis" className="fe-serif" style={{ fontSize: 24, textDecoration: 'none', marginRight: 'auto' }}>ForgeQuote <span className="fe-mono" style={{ fontSize: 11, color: MUTE, letterSpacing: '.1em' }}>· INVESTORS</span></a>
          <Link to="/signup" className="fe-btn fe-pri" style={{ minHeight: 40, padding: '0 18px' }}>Try the product</Link>
        </nav>
      </header>

      <div className="fe-wrap">
        <nav className="fe-index" aria-label="Sections">
          {SECTIONS.map(([id, label], i) => (
            <a key={id} href={`#${id}`} aria-current={active === id}>
              <span>{String(i + 1).padStart(2, '0')}</span>
              {label}
            </a>
          ))}
        </nav>

        <main>
          <section id="thesis" style={{ padding: '72px 0 56px' }}>
            <p className="fe-mono" style={{ margin: 0, fontSize: 12, letterSpacing: '.16em', color: MINT }}>THE CASE IN BRIEF</p>
            <h1 className="fe-serif" style={{ margin: '16px 0 0', fontSize: 'clamp(40px, 6.2vw, 84px)', lineHeight: 1.02, letterSpacing: '-0.02em', maxWidth: 940 }}>
              Every CNC shop prices from experience. We make that experience <em style={{ color: MINT }}>explainable</em>, then repeatable.
            </h1>
            <div style={{ marginTop: 40, display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(230px, 1fr))', gap: 16 }}>
              {[
                ['The problem', 'Quoting a machined part leans on one estimator’s judgement. The result is slow, hard to defend and hard to track.'],
                ['Who has it', 'CNC job shops, starting with India: owners and estimators answering customer RFQs.'],
                ['The solution', 'Upload CAD, get a fully itemized price on the shop’s own rates, send one link the customer can accept.'],
                ['Why it’s different', 'Exact geometry, an explainable price, per-shop rates and a closed quote-to-answer loop.'],
              ].map(([t, d], i) => (
                <Reveal key={t} delay={i * 80}>
                  <div className="fe-card" style={{ height: '100%', boxSizing: 'border-box' }}>
                    <p className="fe-mono" style={{ margin: 0, fontSize: 11, letterSpacing: '.14em', color: GOLD }}>{t.toUpperCase()}</p>
                    <p style={{ margin: '10px 0 0', color: '#CFD7E6' }}>{d}</p>
                  </div>
                </Reveal>
              ))}
            </div>
          </section>

          <section id="problem" className="fe-sec">
            <p className="fe-mono" style={{ margin: 0, fontSize: 12, letterSpacing: '.16em', color: MINT }}>01 · PROBLEM</p>
            <h2 className="fe-serif" style={{ margin: '12px 0 0', fontSize: 'clamp(32px, 4.4vw, 56px)', lineHeight: 1.06, maxWidth: 760 }}>A price with no working is a price nobody can check.</h2>
            <p style={{ margin: '18px 0 0', color: '#CFD7E6', maxWidth: 680, fontSize: 18 }}>When a quote is a number in a message, the buyer can only accept or haggle, the shop cannot see why one job was priced differently from the last, and nothing records whether it was ever answered.</p>
            <div style={{ marginTop: 22 }}><Placeholder label="Sourced evidence">Add a sourced figure or customer finding for how long quoting takes today and how often quotes go unanswered. Do not estimate it here.</Placeholder></div>
          </section>

          <section id="product" className="fe-sec">
            <p className="fe-mono" style={{ margin: 0, fontSize: 12, letterSpacing: '.16em', color: MINT }}>02 · PRODUCT</p>
            <h2 className="fe-serif" style={{ margin: '12px 0 0', fontSize: 'clamp(32px, 4.4vw, 56px)', lineHeight: 1.06, maxWidth: 760 }}>The same part, priced the same way every time.</h2>
            <p style={{ margin: '18px 0 22px', color: '#CFD7E6', maxWidth: 640, fontSize: 18 }}>The sample L-bracket across four order sizes. Choose a material and read the measured price per piece.</p>
            <div role="group" aria-label="Material" style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
              {MATERIALS.map((m) => <button key={m.id} className="fe-chip" aria-pressed={matId === m.id} onClick={() => setMatId(m.id)}>{m.short}</button>)}
            </div>
            <div className="fe-card fe-mono" style={{ marginTop: 18, padding: 0, overflowX: 'auto' }}>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(5, minmax(96px, 1fr))', minWidth: 520, fontSize: 13 }}>
                {['QTY', 'STOCK', 'MACHINING', 'OVERHEAD+MARGIN', 'UNIT PRICE'].map((h) => <div key={h} style={{ padding: '12px 16px', color: MUTE, fontSize: 11, letterSpacing: '.1em', borderBottom: `1px solid ${LINE}` }}>{h}</div>)}
                {rows.map((r) => (
                  <div key={r.q} style={{ display: 'contents' }}>
                    <div style={{ padding: '14px 16px', borderBottom: `1px solid ${LINE}` }}>{r.q}</div>
                    <div style={{ padding: '14px 16px', borderBottom: `1px solid ${LINE}` }}>{inr(r.stock, 2)}</div>
                    <div style={{ padding: '14px 16px', borderBottom: `1px solid ${LINE}` }}>{inr(r.machining, 2)}</div>
                    <div style={{ padding: '14px 16px', borderBottom: `1px solid ${LINE}` }}>{inr(r.overheadAndMargin, 2)}</div>
                    <div style={{ padding: '14px 16px', borderBottom: `1px solid ${LINE}`, color: MINT, fontWeight: 500 }}>{inr(r.unit, 2)}</div>
                  </div>
                ))}
              </div>
            </div>
            <div style={{ marginTop: 14 }}><SimBadge>Measured on the real engine · as machined · 3-axis VMC at ₹700/hr</SimBadge></div>
          </section>

          <section id="different" className="fe-sec">
            <p className="fe-mono" style={{ margin: 0, fontSize: 12, letterSpacing: '.16em', color: MINT }}>03 · WHY IT’S DIFFERENT</p>
            <h2 className="fe-serif" style={{ margin: '12px 0 28px', fontSize: 'clamp(32px, 4.4vw, 56px)', lineHeight: 1.06, maxWidth: 760 }}>Five things the product does today, each traceable to code.</h2>
            <div style={{ display: 'grid', gap: 14 }}>
              {DIFF.map(([t, d, src]) => (
                <Reveal key={t}>
                  <div className="fe-card fe-diff">
                    <h3 className="fe-serif" style={{ margin: 0, fontSize: 28, lineHeight: 1.1 }}>{t}</h3>
                    <div>
                      <p style={{ margin: 0, color: '#CFD7E6' }}>{d}</p>
                      <p className="fe-mono" style={{ margin: '8px 0 0', fontSize: 12, color: MUTE }}>Source: {src}</p>
                    </div>
                  </div>
                </Reveal>
              ))}
            </div>
          </section>

          <section id="market" className="fe-sec">
            <p className="fe-mono" style={{ margin: 0, fontSize: 12, letterSpacing: '.16em', color: MINT }}>04 · MARKET</p>
            <h2 className="fe-serif" style={{ margin: '12px 0 0', fontSize: 'clamp(32px, 4.4vw, 56px)', lineHeight: 1.06, maxWidth: 760 }}>Size it with numbers you can defend.</h2>
            <div style={{ marginTop: 20 }}><Placeholder label="Market size">{PLACEHOLDER.market}</Placeholder></div>
            <div className="fe-card" style={{ marginTop: 18 }}>
              <p style={{ margin: '0 0 14px', fontWeight: 700 }}>Revenue arithmetic on your own assumptions</p>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 14 }}>
                <label style={{ fontSize: 13, color: MUTE }}>Shops you could serve<input className="fe-in" inputMode="numeric" value={shops} onChange={(e) => setShops(e.target.value)} placeholder="enter a sourced number" /></label>
                <label style={{ fontSize: 13, color: MUTE }}>Adoption, % of those shops<input className="fe-in" inputMode="decimal" value={adopt} onChange={(e) => setAdopt(e.target.value)} placeholder="e.g. your assumption" /></label>
                <label style={{ fontSize: 13, color: MUTE }}>Plan price, ₹ a month<input className="fe-in" inputMode="numeric" value={price} onChange={(e) => setPrice(e.target.value)} /></label>
              </div>
              <p className="fe-serif" style={{ margin: '20px 0 0', fontSize: 40, lineHeight: 1.1 }} aria-live="polite">{valid ? `${inr(monthly * 12)} a year` : 'Enter your assumptions'}</p>
              <p style={{ margin: '4px 0 0', fontSize: 13, color: MUTE }}>{valid ? `${inr(monthly)} a month at ₹${pr.toLocaleString('en-IN')} a plan. ` : ''}Arithmetic only. It is not a forecast and uses no data of ours.</p>
            </div>
          </section>

          <section id="scale" className="fe-sec">
            <p className="fe-mono" style={{ margin: 0, fontSize: 12, letterSpacing: '.16em', color: MINT }}>05 · SCALE AND DEFENSIBILITY</p>
            <h2 className="fe-serif" style={{ margin: '12px 0 22px', fontSize: 'clamp(32px, 4.4vw, 56px)', lineHeight: 1.06, maxWidth: 760 }}>A layered monolith, built to isolate heavy work.</h2>
            <div className="fe-card" style={{ padding: 12 }}>
              <svg viewBox="0 0 800 210" role="group" aria-label="System architecture" style={{ width: '100%', height: 'auto', display: 'block' }}>
                <g stroke={LINE} strokeWidth="2" fill="none"><path d="M160 50H220M360 50H420M560 50H620M490 80V120M690 80V120M360 150H420M290 80V120" /></g>
                {ARCH.map((a2) => (
                  <g key={a2.id} className="fe-node" role="button" tabIndex={0} aria-pressed={node === a2.id} aria-label={a2.label} onClick={() => setNode(a2.id)} onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && setNode(a2.id)}>
                    <rect x={a2.x} y={a2.y} width="140" height="60" rx="12" fill={node === a2.id ? '#1F3A33' : PANEL} stroke={node === a2.id ? MINT : LINE} strokeWidth="2" />
                    <text x={a2.x + 70} y={a2.y + 36} textAnchor="middle" fill={TEXT} fontSize="15" fontWeight="600" fontFamily="Hanken Grotesk, sans-serif">{a2.label}</text>
                  </g>
                ))}
              </svg>
              <p style={{ margin: '4px 14px 14px', color: '#CFD7E6' }}><strong style={{ color: MINT }}>{cur.label}.</strong> {cur.d}</p>
            </div>
            <div style={{ marginTop: 16, display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 14 }}>
              <div className="fe-card"><h3 style={{ margin: '0 0 6px', fontSize: 17 }}>The data loop</h3><p style={{ margin: 0, color: '#CFD7E6' }}>Each quote stores the engine’s predicted costing. Actual costs can be recorded against it, building the dataset needed to refit the model over time.</p></div>
              <div className="fe-card"><h3 style={{ margin: '0 0 6px', fontSize: 17 }}>The honest limit</h3><p style={{ margin: 0, color: '#CFD7E6' }}>Machining time is parametric, with a documented accuracy band of about ±40%. The loop above exists to narrow it, and it is still collecting data.</p></div>
            </div>
          </section>

          <section id="model" className="fe-sec">
            <p className="fe-mono" style={{ margin: 0, fontSize: 12, letterSpacing: '.16em', color: MINT }}>06 · BUSINESS MODEL</p>
            <h2 className="fe-serif" style={{ margin: '12px 0 22px', fontSize: 'clamp(32px, 4.4vw, 56px)', lineHeight: 1.06, maxWidth: 760 }}>A monthly subscription per shop.</h2>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 14 }}>
              {VERIFIED.plans.map((p) => (
                <div key={p.name} className="fe-card"><p className="fe-mono" style={{ margin: 0, fontSize: 11, color: GOLD, letterSpacing: '.12em' }}>{p.name.toUpperCase()}</p><p className="fe-serif" style={{ margin: '8px 0 6px', fontSize: 34 }}>{p.price}</p><p style={{ margin: 0, color: '#CFD7E6' }}>{p.note}</p></div>
              ))}
            </div>
            <p style={{ margin: '14px 0 0', color: MUTE, fontSize: 14 }}>Today, plans are activated by hand. Online payment is on the roadmap. Source: {VERIFIED.source}.</p>
            <div role="group" aria-label="Product status" style={{ display: 'flex', gap: 10, marginTop: 28 }}>
              <button className="fe-chip" aria-pressed={!roadmap} onClick={() => setRoadmap(false)}>Built today</button>
              <button className="fe-chip" aria-pressed={roadmap} onClick={() => setRoadmap(true)}>On the roadmap</button>
            </div>
            <ul style={{ margin: '16px 0 0', padding: 0, listStyle: 'none', display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: 10 }} aria-live="polite">
              {(roadmap ? PLANNED : BUILT).map((x) => (
                <li key={x} className="fe-card" style={{ padding: '14px 16px', display: 'flex', gap: 10 }}><span aria-hidden="true" style={{ color: roadmap ? GOLD : MINT }}>{roadmap ? '◌' : '✓'}</span>{x}</li>
              ))}
            </ul>
            <p style={{ margin: '12px 0 0', color: MUTE, fontSize: 13 }}>Source: docs/PROJECT_REPORT.md, section 9.</p>
          </section>

          <section id="traction" className="fe-sec">
            <p className="fe-mono" style={{ margin: 0, fontSize: 12, letterSpacing: '.16em', color: MINT }}>07 · TRACTION</p>
            <h2 className="fe-serif" style={{ margin: '12px 0 22px', fontSize: 'clamp(32px, 4.4vw, 56px)', lineHeight: 1.06, maxWidth: 760 }}>Evidence goes here, and only evidence.</h2>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 14 }}>
              <Placeholder label="Usage">{PLACEHOLDER.traction}</Placeholder>
              <Placeholder label="Customers">{PLACEHOLDER.customers}</Placeholder>
              <Placeholder label="Testimonial">{PLACEHOLDER.testimonial}</Placeholder>
            </div>
          </section>

          <section id="next" className="fe-sec" style={{ paddingBottom: 160 }}>
            <p className="fe-mono" style={{ margin: 0, fontSize: 12, letterSpacing: '.16em', color: MINT }}>08 · NEXT</p>
            <h2 className="fe-serif" style={{ margin: '12px 0 0', fontSize: 'clamp(36px, 5.4vw, 72px)', lineHeight: 1.04, maxWidth: 820 }}>Quote the sample part yourself. It takes a few minutes.</h2>
            <div style={{ marginTop: 26, display: 'flex', gap: 12, flexWrap: 'wrap' }}>
              <Link to="/signup" className="fe-btn fe-pri">Try the product</Link>
              <Link to="/lab/interactive" className="fe-btn">Walk through a quote</Link>
            </div>
            <div style={{ marginTop: 26, display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 14 }}>
              <Placeholder label="The ask">{PLACEHOLDER.ask}</Placeholder>
              <Placeholder label="Contact">{PLACEHOLDER.contact}</Placeholder>
            </div>
          </section>
        </main>
      </div>
      <LabSwitcher current="investor" />
    </div>
  );
}
