import { Component, lazy, Suspense, useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from 'react';
import { Link } from 'react-router-dom';
import { LabSwitcher, Reveal, ScopedCss, SimBadge, inr, useFonts, useLabMeta, usePrefersReducedMotion, useSectionProgress } from './labKit';
import { lookup } from './labData';

// three.js is only fetched once this page is opened.
const BracketScene = lazy(() => import('./BracketScene'));

const CYAN = '#5BE3FF';
const AMBER = '#FFB454';

const CSS = `
.fa{background:#05070A;color:#E9EEF5;font-family:'Sora',system-ui,sans-serif;line-height:1.55;overflow-x:clip}
.fa a{color:inherit}
.fa-mono{font-family:'JetBrains Mono',ui-monospace,monospace}
.fa-grid{background-image:linear-gradient(rgba(91,227,255,.05) 1px,transparent 1px),linear-gradient(90deg,rgba(91,227,255,.05) 1px,transparent 1px);background-size:56px 56px}
.fa-hero{position:relative;min-height:100svh;display:grid;grid-template-columns:minmax(0,1.05fr) minmax(0,1fr);align-items:center;max-width:1320px;margin:0 auto;padding:96px 28px 56px;gap:24px}
.fa-stage{position:sticky;top:0;height:100svh;display:grid;grid-template-columns:minmax(0,.9fr) minmax(0,1.2fr);align-items:center;max-width:1320px;margin:0 auto;padding:0 28px;gap:24px}
.fa-btn{display:inline-flex;align-items:center;min-height:48px;padding:0 24px;border-radius:999px;font-weight:600;text-decoration:none;transition:transform .2s,box-shadow .2s,background .2s}
.fa-btn:hover{transform:translateY(-2px)}
.fa-pri{background:${CYAN};color:#031116!important;box-shadow:0 0 0 0 rgba(91,227,255,.5)}
.fa-pri:hover{box-shadow:0 0 36px 2px rgba(91,227,255,.35)}
.fa-sec{border:1px solid #2B3340;color:#E9EEF5}
.fa-sec:hover{border-color:${CYAN}}
.fa-node{cursor:pointer;background:transparent;border:1px solid #232B37;color:#9AA7B8;border-radius:14px;padding:14px 16px;text-align:left;font:inherit;min-height:64px;transition:border-color .2s,color .2s,background .2s}
.fa-node:hover{border-color:#3A4658;color:#E9EEF5}
.fa-node[aria-selected=true]{border-color:${CYAN};color:#fff;background:rgba(91,227,255,.07)}
@media(max-width:860px){
 .fa-hero{grid-template-columns:1fr;padding-top:84px}
 .fa-scenewrap{order:-1}
 .fa-hero .fa-scene{height:42svh!important}
 .fa-navlink{display:none!important}
 .fa-stage{grid-template-columns:1fr;grid-template-rows:auto minmax(0,1fr);align-content:start;padding-top:76px;padding-bottom:70px;gap:8px}
 .fa-stage .fa-scene{height:100%!important;min-height:180px}
 .fa-body{display:none}
 .fa-nav{flex-wrap:nowrap!important;gap:12px!important}
 .fa-cta{padding:0 14px!important;font-size:13px!important}
}
@media(prefers-reduced-motion:no-preference){html{scroll-behavior:smooth}.fa-float{animation:fa-f 6s ease-in-out infinite}}
@keyframes fa-f{0%,100%{transform:translateY(0)}50%{transform:translateY(-6px)}}
`;

class SceneBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <svg viewBox="0 0 300 220" role="img" aria-label="Outline of the L-bracket sample part" style={{ width: '100%', height: '100%' }}>
        <path d="M60 170 H240 V125 H120 V50 H60 Z" fill="none" stroke={CYAN} strokeWidth="2" />
        <text x="150" y="196" textAnchor="middle" fill="#9AA7B8" fontSize="11" fontFamily="monospace">3D preview unavailable on this device</text>
      </svg>
    );
  }
}

/** True while the element is on screen, so the 3D loop can pause off-screen. */
function useOnScreen<T extends HTMLElement>(): [RefObject<T>, boolean] {
  const ref = useRef<T>(null);
  const [on, setOn] = useState(true);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof IntersectionObserver === 'undefined') return;
    const io = new IntersectionObserver(([e]) => setOn(e.isIntersecting), { rootMargin: '120px' });
    io.observe(el);
    return () => io.disconnect();
  }, []);
  return [ref, on];
}

function SceneSlot({ mode, progress, height, label }: { mode: 'hero' | 'scroll'; progress: RefObject<number>; height: string; label: string }) {
  const [ref, on] = useOnScreen<HTMLDivElement>();
  const reduced = usePrefersReducedMotion();
  const coarse = useMemo(() => typeof window !== 'undefined' && window.matchMedia('(pointer: coarse)').matches, []);
  return (
    <div ref={ref} className="fa-scene" role="img" aria-label={label} style={{ position: 'relative', height, minHeight: 260 }}>
      <SceneBoundary>
        <Suspense fallback={null}>
          <BracketScene mode={mode} progress={progress} reduced={reduced} coarse={coarse} active={on} />
        </Suspense>
      </SceneBoundary>
    </div>
  );
}

const STAGES = [
  { k: 'STOCK', title: 'It starts as a billet.', body: 'Stock is bought the way a shop buys it: the part’s bounding box plus 3 mm a side, weighed at your ₹/kg, less scrap credit.' },
  { k: 'MACHINING', title: 'Then the cutter walks the part.', body: 'Cycle time is built from material removal, features such as holes, finishing passes and setups, at your machine rate.' },
  { k: 'FINISH + INSPECTION', title: 'Finish and inspection are lines of their own.', body: 'As machined adds nothing. Anodizing, bead blasting and each inspection level add a priced line you can see.' },
  { k: 'OVERHEAD + MARGIN', title: 'Overheads and margin are shown, not hidden.', body: 'Overheads, risk and your margin sit on top, in the open, so the price can be defended to a buyer.' },
  { k: 'ONE LINK', title: 'One link goes to your customer.', body: 'A branded PDF with GST broken out, and a page where they accept or decline. No account needed.' },
];

const PIPE = [
  { k: 'STEP or STL', d: 'Drop a file up to 100 MB. STEP carries the exact surfaces; STL is a triangle mesh.' },
  { k: 'Exact geometry', d: 'For STEP files the engine reads the true boundary surfaces: exact volume, hole diameters and depths, and the machining directions that set the number of setups. STL falls back to mesh analysis.' },
  { k: 'DFM checks', d: 'Thin walls, deep or tiny holes, multi-body files and extreme aspect ratios are flagged, and each one carries a cost effect.' },
  { k: 'Pricing engine', d: 'A deterministic model: stock, machining time, setups, CAM, tooling, finish, inspection, margin. Your rates, not a marketplace average.' },
  { k: 'Quote and link', d: 'A branded PDF with the GST split (CGST + SGST or IGST) and a share link your customer opens without an account.' },
  { k: 'Response', d: 'The customer accepts or declines once, and the answer is final. You see it on your dashboard.' },
];

export default function ConceptFuture() {
  useLabMeta('A · The Future Is Here');
  useFonts('https://fonts.googleapis.com/css2?family=Sora:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap');
  const reduced = usePrefersReducedMotion();
  const heroProgress = useRef(1);
  const [storyRef, p, live] = useSectionProgress<HTMLElement>();
  const [pipe, setPipe] = useState(0);
  const row = useMemo(() => lookup('al6061', 'asm', 1), []);

  const stage = Math.min(Math.floor(p * STAGES.length), STAGES.length - 1);
  const lineValues = [row.stock, row.machining, row.finish + row.inspection, row.overheadAndMargin];
  const shown = lineValues.map((v, i) => {
    const t = Math.min(Math.max(p * STAGES.length - i, 0), 1);
    return v * (reduced ? (p * STAGES.length > i ? 1 : 0) : t);
  });
  const running = shown.reduce((a, b) => a + b, 0);

  return (
    <div className="fa">
      <ScopedCss css={CSS} />

      <header style={{ position: 'fixed', inset: '0 0 auto 0', zIndex: 50, background: 'linear-gradient(#05070A,rgba(5,7,10,0))' }}>
        <nav aria-label="Primary" className="fa-nav" style={{ maxWidth: 1320, margin: '0 auto', padding: '16px 28px', display: 'flex', alignItems: 'center', gap: 24, flexWrap: 'wrap' }}>
          <a href="#top" style={{ fontWeight: 700, fontSize: 19, textDecoration: 'none', marginRight: 'auto', letterSpacing: '-0.01em' }}>ForgeQuote</a>
          <a href="#story" className="fa-mono fa-navlink" style={{ fontSize: 12, letterSpacing: '0.1em', textDecoration: 'none', color: '#9AA7B8' }}>PRICE BUILD-UP</a>
          <a href="#pipeline" className="fa-mono fa-navlink" style={{ fontSize: 12, letterSpacing: '0.1em', textDecoration: 'none', color: '#9AA7B8' }}>PIPELINE</a>
          <Link to="/login" className="fa-mono fa-navlink" style={{ fontSize: 12, letterSpacing: '0.1em', textDecoration: 'none', color: '#9AA7B8' }}>SIGN IN</Link>
          <Link to="/signup" className="fa-btn fa-pri fa-cta" style={{ minHeight: 40, padding: '0 18px', fontSize: 14 }}>Quote the sample part</Link>
        </nav>
      </header>

      <main id="top">
        <section className="fa-grid">
          <div className="fa-hero">
            <div>
              <p className="fa-mono" style={{ margin: 0, fontSize: 12, letterSpacing: '0.2em', color: CYAN }}>CAD-MEASURED · BENCHMARK-PRICED</p>
              <h1 style={{ margin: '18px 0 0', fontSize: 'clamp(40px, 6.4vw, 84px)', lineHeight: 1.0, letterSpacing: '-0.035em', fontWeight: 600 }}>
                Machined from your CAD file.
                <br />
                <span style={{ color: CYAN }}>Priced to the rupee.</span>
              </h1>
              <p style={{ margin: '24px 0 0', fontSize: 'clamp(16px, 1.5vw, 20px)', color: '#A8B3C2', maxWidth: 540 }}>
                ForgeQuote reads the exact geometry of a STEP or STL file, prices it on your own machine and material rates, and sends your customer one link to accept.
              </p>
              <div style={{ marginTop: 32, display: 'flex', flexWrap: 'wrap', gap: 12 }}>
                <Link to="/signup" className="fa-btn fa-pri">Quote the sample part, free</Link>
                <a href="#story" className="fa-btn fa-sec">Watch a price get built</a>
              </div>
            </div>
            <div className="fa-scenewrap" style={{ position: 'relative' }}>
              <SceneSlot mode="hero" progress={heroProgress} height="72svh" label="Interactive 3D model of the sample L-bracket. Drag to rotate." />
              <div className="fa-mono fa-float" style={{ position: 'absolute', left: '4%', top: '12%', fontSize: 12, border: `1px solid ${CYAN}`, borderRadius: 8, padding: '6px 10px', background: 'rgba(5,7,10,.7)' }}>60 × 40 × 12 mm</div>
              <div className="fa-mono fa-float" style={{ position: 'absolute', right: '4%', bottom: '16%', fontSize: 12, border: `1px solid ${AMBER}`, color: AMBER, borderRadius: 8, padding: '6px 10px', background: 'rgba(5,7,10,.7)' }}>16.8 cm³ · measured</div>
              <p className="fa-mono" style={{ position: 'absolute', left: 0, right: 0, bottom: 0, margin: 0, textAlign: 'center', fontSize: 11, letterSpacing: '0.12em', color: '#657288' }}>DRAG TO ROTATE · THE REAL SAMPLE PART</p>
            </div>
          </div>
        </section>

        <section style={{ maxWidth: 1100, margin: '0 auto', padding: '56px 28px 72px' }}>
          <Reveal>
            <p className="fa-mono" style={{ margin: 0, fontSize: 12, letterSpacing: '0.2em', color: AMBER }}>THE PROBLEM</p>
            <h2 style={{ margin: '14px 0 0', fontSize: 'clamp(28px, 4vw, 52px)', lineHeight: 1.08, letterSpacing: '-0.025em', fontWeight: 600, maxWidth: 900 }}>
              A customer sends a drawing. The price that comes back is a number in a message.
            </h2>
          </Reveal>
          <Reveal delay={120}>
            <p style={{ margin: '20px 0 0', color: '#A8B3C2', fontSize: 18, maxWidth: 720 }}>
              No working shown, no record of whether it was opened, no way for the buyer to say yes without a phone call. ForgeQuote turns the same part into a line-by-line quote and one link.
            </p>
          </Reveal>
        </section>

        <section id="story" ref={storyRef} aria-label="How a price is built" style={{ height: '480svh', position: 'relative' }}>
          <div className="fa-stage">
            <div>
              <p className="fa-mono" style={{ margin: 0, fontSize: 12, letterSpacing: '0.2em', color: CYAN }}>STEP {stage + 1} OF {STAGES.length} · {STAGES[stage].k}</p>
              <h2 style={{ margin: '14px 0 0', fontSize: 'clamp(26px, 3.4vw, 44px)', lineHeight: 1.08, letterSpacing: '-0.025em', fontWeight: 600 }}>{STAGES[stage].title}</h2>
              <p className="fa-body" style={{ margin: '16px 0 0', color: '#A8B3C2', fontSize: 17, maxWidth: 460 }}>{STAGES[stage].body}</p>
              <div style={{ marginTop: 22 }} className="fa-mono">
                {['Stock', 'Machining', 'Finish + inspection', 'Overheads + margin'].map((name, i) => (
                  <div key={name} style={{ display: 'flex', justifyContent: 'space-between', gap: 12, padding: '9px 0', borderBottom: '1px solid #1B222C', fontSize: 14, opacity: shown[i] > 0 ? 1 : 0.25, transition: 'opacity .3s' }}>
                    <span style={{ color: '#9AA7B8' }}>{name}</span>
                    <span>{inr(shown[i], 2)}</span>
                  </div>
                ))}
                <div style={{ display: 'flex', justifyContent: 'space-between', padding: '12px 0 0', fontSize: 18, color: CYAN }}>
                  <span>Unit price</span>
                  <span>{inr(running, 2)}</span>
                </div>
              </div>
              <div style={{ marginTop: 16, color: '#7C8798' }}><SimBadge>Sample part · aluminium 6061 · measured</SimBadge></div>
            </div>
            <SceneSlot mode="scroll" progress={live} height="min(78svh, 640px)" label="The sample bracket being machined into view as you scroll." />
          </div>
        </section>

        <section id="pipeline" style={{ maxWidth: 1100, margin: '0 auto', padding: '40px 28px 96px' }}>
          <Reveal>
            <p className="fa-mono" style={{ margin: 0, fontSize: 12, letterSpacing: '0.2em', color: AMBER }}>UNDER THE HOOD</p>
            <h2 style={{ margin: '14px 0 28px', fontSize: 'clamp(28px, 4vw, 52px)', lineHeight: 1.08, letterSpacing: '-0.025em', fontWeight: 600 }}>From file to answer in six steps.</h2>
          </Reveal>
          <div role="tablist" aria-label="Pipeline steps" style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: 10 }}>
            {PIPE.map((n, i) => (
              <button key={n.k} role="tab" id={`fa-tab-${i}`} aria-selected={pipe === i} aria-controls="fa-panel" className="fa-node" onClick={() => setPipe(i)}>
                <span className="fa-mono" style={{ display: 'block', fontSize: 11, letterSpacing: '0.14em', color: pipe === i ? CYAN : '#657288' }}>{String(i + 1).padStart(2, '0')}</span>
                {n.k}
              </button>
            ))}
          </div>
          <div id="fa-panel" role="tabpanel" aria-labelledby={`fa-tab-${pipe}`} style={{ marginTop: 18, border: '1px solid #232B37', borderRadius: 16, padding: '24px 26px', minHeight: 112, background: 'rgba(91,227,255,.03)' }}>
            <p style={{ margin: 0, fontSize: 'clamp(17px, 1.6vw, 21px)', color: '#D5DCE7', maxWidth: 820 }}>{PIPE[pipe].d}</p>
          </div>
        </section>

        <section style={{ borderTop: '1px solid #151B24', background: 'radial-gradient(ellipse at 50% 130%, #2A1B0A 0%, #05070A 62%)' }}>
          <div style={{ maxWidth: 980, margin: '0 auto', padding: '110px 28px 150px', textAlign: 'center' }}>
            <Reveal>
              <h2 style={{ margin: 0, fontSize: 'clamp(34px, 5.6vw, 72px)', lineHeight: 1.02, letterSpacing: '-0.035em', fontWeight: 600 }}>Quote your first part in the next five minutes.</h2>
              <p style={{ margin: '22px auto 0', maxWidth: 560, color: '#A8B3C2', fontSize: 18 }}>Free on the sample part. ₹1,999 a month when you quote your own STEP and STL files.</p>
              <div style={{ marginTop: 32, display: 'flex', gap: 12, justifyContent: 'center', flexWrap: 'wrap' }}>
                <Link to="/signup" className="fa-btn fa-pri">Create your workspace</Link>
                <Link to="/login" className="fa-btn fa-sec">Sign in</Link>
              </div>
            </Reveal>
          </div>
        </section>
      </main>
      <LabSwitcher current="future" />
    </div>
  );
}
