import { useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { QTYS, lookup } from './labData';
import { LabSwitcher, ScopedCss, SimBadge, inr, useFonts, useLabMeta, usePrefersReducedMotion } from './labKit';

const BONE = '#EDE8DC';
const BLACK = '#0E0E0E';
const HOT = '#FF4A1C';

const CSS = `
.fd{background:${BONE};color:${BLACK};font-family:'Space Grotesk',system-ui,sans-serif;line-height:1.5;overflow-x:clip}
.fd a{color:inherit}
.fd-big{font-family:'Anton',Impact,sans-serif;font-weight:400;text-transform:uppercase;line-height:.88;letter-spacing:-.01em;margin:0}
.fd-mono{font-family:'Space Mono',ui-monospace,monospace}
.fd-rail{position:fixed;left:0;top:0;bottom:0;width:72px;border-right:3px solid ${BLACK};background:${BONE};z-index:60;display:flex;flex-direction:column;align-items:center;justify-content:space-between;padding:18px 0}
.fd-main{margin-left:72px}
.fd-vert{writing-mode:vertical-rl;transform:rotate(180deg);font-family:'Anton',sans-serif;font-size:26px;letter-spacing:.06em;text-decoration:none}
.fd-idx a{display:flex;align-items:center;justify-content:center;width:44px;height:44px;margin:2px 0;border:2px solid transparent;font:700 13px 'Space Mono',monospace;text-decoration:none;transition:background .15s,color .15s}
.fd-idx a:hover{background:${BLACK};color:${BONE}}
.fd-idx a[aria-current=true]{background:${HOT};border-color:${BLACK}}
.fd-word{display:block;transition:transform .25s cubic-bezier(.2,.8,.2,1),color .2s}
.fd-word:hover{transform:translateX(24px) skewX(-6deg);color:${HOT}}
.fd-tape{display:flex;width:max-content;animation:fd-t 38s linear infinite}
.fd-tapewrap:hover .fd-tape{animation-play-state:paused}
@keyframes fd-t{to{transform:translateX(-50%)}}
.fd-btn{display:inline-flex;align-items:center;min-height:56px;padding:0 28px;font:700 17px 'Space Grotesk',sans-serif;text-decoration:none;border:3px solid ${BLACK};background:${HOT};color:${BLACK};box-shadow:6px 6px 0 ${BLACK};transition:transform .12s,box-shadow .12s;cursor:pointer}
.fd-btn:hover{transform:translate(3px,3px);box-shadow:3px 3px 0 ${BLACK}}
.fd-btn.alt{background:${BONE}}
.fd-q{font:400 clamp(26px,3.4vw,44px)/1 'Anton',sans-serif;text-transform:uppercase;min-width:92px;min-height:56px;border:3px solid ${BLACK};background:${BONE};color:${BLACK};cursor:pointer;transition:background .12s,color .12s}
.fd-q:hover{background:${BLACK};color:${BONE}}
.fd-q[aria-pressed=true]{background:${HOT};color:${BLACK}}
.fd-snap{display:flex;gap:0;overflow-x:auto;scroll-snap-type:x mandatory;border-top:3px solid ${BLACK};border-bottom:3px solid ${BLACK};scrollbar-width:thin}
.fd-panel{flex:0 0 min(86vw,720px);scroll-snap-align:start;border-right:3px solid ${BLACK};padding:34px 34px 40px;min-height:380px;display:flex;flex-direction:column;justify-content:space-between}
.fd-top{display:none}
@media(max-width:860px){
 .fd-rail{display:none}.fd-main{margin-left:0}
 .fd-top{display:flex;position:sticky;top:0;z-index:60;justify-content:space-between;align-items:center;padding:12px 16px;background:${BONE};border-bottom:3px solid ${BLACK}}
 .fd-word:hover{transform:none}
}
@media(prefers-reduced-motion:reduce){.fd-tape{animation:none;flex-wrap:wrap;width:auto}}
@media(prefers-reduced-motion:no-preference){html{scroll-behavior:smooth}}
`;

const SECTIONS = [
  { id: 'top', n: '01', label: 'Top' },
  { id: 'old', n: '02', label: 'Old way' },
  { id: 'moves', n: '03', label: 'Four moves' },
  { id: 'price', n: '04', label: 'The price' },
  { id: 'start', n: '05', label: 'Start' },
];

const MOVES = [
  ['01', 'Drop', 'STEP or STL. Holes, walls and setups are measured from the file.'],
  ['02', 'Set', 'Customer first. Then material, finish, tolerance, machine, quantity.'],
  ['03', 'Check', 'Every line shows its working. Manufacturability flags show what they cost.'],
  ['04', 'Send', 'One link. Your customer accepts or declines. The answer is final.'],
];

/** Counts a number up or down to its target. Jumps straight there when motion is reduced. */
function useTween(target: number, reduced: boolean): number {
  const [v, setV] = useState(target);
  const from = useRef(target);
  useEffect(() => {
    if (reduced) {
      setV(target);
      from.current = target;
      return;
    }
    const start = from.current;
    const t0 = performance.now();
    let raf = 0;
    const tick = (now: number) => {
      const k = Math.min((now - t0) / 650, 1);
      const eased = 1 - Math.pow(1 - k, 3);
      const cur = start + (target - start) * eased;
      setV(cur);
      from.current = cur;
      if (k < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [target, reduced]);
  return v;
}

export default function ConceptBold() {
  useLabMeta('D · Bold Disruptor');
  useFonts('https://fonts.googleapis.com/css2?family=Anton&family=Space+Grotesk:wght@400;500;700&family=Space+Mono:wght@400;700&display=swap');
  const reduced = usePrefersReducedMotion();
  const [active, setActive] = useState('top');
  const [oldWay, setOldWay] = useState(true);
  const [qty, setQty] = useState<(typeof QTYS)[number]>(100);
  const snap = useRef<HTMLDivElement>(null);
  const row = useMemo(() => lookup('al6061', 'asm', 1), []);
  const unit = useTween(lookup('al6061', 'asm', qty).unit, reduced);

  useEffect(() => {
    if (typeof IntersectionObserver === 'undefined') return;
    const io = new IntersectionObserver(
      (entries) => entries.forEach((e) => e.isIntersecting && setActive(e.target.id)),
      { rootMargin: '-45% 0px -50% 0px' },
    );
    SECTIONS.forEach((s) => {
      const el = document.getElementById(s.id);
      if (el) io.observe(el);
    });
    return () => io.disconnect();
  }, []);

  const scrollPanels = (dir: 1 | -1) => snap.current?.scrollBy({ left: dir * Math.min(window.innerWidth * 0.8, 720), behavior: reduced ? 'auto' : 'smooth' });

  const tapeItems = [
    ['STOCK', inr(row.stock, 2)],
    ['MACHINING', inr(row.machining, 2)],
    ['FINISH + INSPECTION', inr(row.finish + row.inspection, 2)],
    ['OVERHEAD + MARGIN', inr(row.overheadAndMargin, 2)],
    ['TOTAL', inr(row.unit, 2)],
  ];
  const tape = (
    <div style={{ display: 'flex', alignItems: 'center' }}>
      {tapeItems.map(([k, v]) => (
        <span key={k} className="fd-big" style={{ fontSize: 'clamp(34px, 5vw, 64px)', padding: '14px 28px', whiteSpace: 'nowrap' }}>
          {k} <span style={{ color: HOT, WebkitTextStroke: `1px ${BLACK}` }}>{v}</span> <span aria-hidden="true">✺</span>
        </span>
      ))}
    </div>
  );

  return (
    <div className="fd">
      <ScopedCss css={CSS} />
      <aside className="fd-rail" aria-label="Page index">
        <a href="#top" className="fd-vert">FORGEQUOTE</a>
        <nav className="fd-idx" aria-label="Sections">
          {SECTIONS.map((s) => (
            <a key={s.id} href={`#${s.id}`} aria-current={active === s.id} title={s.label} aria-label={s.label}>{s.n}</a>
          ))}
        </nav>
        <Link to="/signup" className="fd-vert" style={{ color: HOT, WebkitTextStroke: `1px ${BLACK}` }}>START →</Link>
      </aside>
      <div className="fd-top">
        <a href="#top" className="fd-big" style={{ fontSize: 28, textDecoration: 'none' }}>ForgeQuote</a>
        <Link to="/signup" className="fd-mono" style={{ fontWeight: 700 }}>START →</Link>
      </div>

      <main className="fd-main">
        <section id="top" style={{ position: 'relative', padding: 'clamp(28px, 5vw, 64px) clamp(18px, 4vw, 56px) 64px', minHeight: '100svh', display: 'flex', flexDirection: 'column', justifyContent: 'center' }}>
          <p className="fd-mono" style={{ margin: '0 0 18px', fontSize: 13, fontWeight: 700, letterSpacing: '.08em' }}>CNC QUOTING · INDIA · PRICED IN ₹</p>
          <h1 className="fd-big" style={{ fontSize: 'clamp(76px, 17vw, 270px)' }}>
            <span className="fd-word">Quote</span>
            <span className="fd-word" style={{ paddingLeft: 'clamp(24px, 8vw, 140px)' }}>like you</span>
            <span className="fd-word" style={{ background: HOT, display: 'inline-block', padding: '0 .08em', border: `4px solid ${BLACK}` }}>mean it.</span>
          </h1>
          <div style={{ marginTop: 40, display: 'flex', flexWrap: 'wrap', gap: 28, alignItems: 'flex-start', justifyContent: 'space-between' }}>
            <p style={{ margin: 0, maxWidth: 480, fontSize: 'clamp(17px, 1.6vw, 21px)', fontWeight: 500 }}>Upload the CAD file. Get a price with every line shown, on your own rates, and one link your customer can say yes to.</p>
            <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
              <Link to="/signup" className="fd-btn">Quote the sample part</Link>
              <a href="#price" className="fd-btn alt">See what 500 does</a>
            </div>
          </div>
        </section>

        <div className="fd-tapewrap" style={{ borderTop: `3px solid ${BLACK}`, borderBottom: `3px solid ${BLACK}`, background: '#fff', overflow: 'hidden' }} aria-label="A real quote, line by line">
          <div className="fd-tape">{tape}<span aria-hidden="true">{tape}</span></div>
        </div>
        <p className="fd-mono" style={{ margin: 0, padding: '8px clamp(18px, 4vw, 56px)', fontSize: 12 }}>↑ The sample bracket, aluminium 6061, one piece. <SimBadge>Measured on the real engine</SimBadge></p>

        <section id="old" style={{ padding: 'clamp(56px, 8vw, 110px) clamp(18px, 4vw, 56px)' }}>
          <h2 className="fd-big" style={{ fontSize: 'clamp(48px, 10vw, 150px)' }}>A number is<br />not a quote.</h2>
          <div role="group" aria-label="Compare the two ways" style={{ marginTop: 36, display: 'flex', flexWrap: 'wrap', gap: 0 }}>
            <button className="fd-q" aria-pressed={oldWay} onClick={() => setOldWay(true)} style={{ padding: '0 22px' }}>The old way</button>
            <button className="fd-q" aria-pressed={!oldWay} onClick={() => setOldWay(false)} style={{ padding: '0 22px', marginLeft: -3 }}>ForgeQuote</button>
          </div>
          <div style={{ marginTop: -3, border: `3px solid ${BLACK}`, background: oldWay ? '#fff' : HOT, padding: 'clamp(22px, 3.5vw, 44px)', minHeight: 270, transition: 'background .25s' }} aria-live="polite">
            {oldWay ? (
              <>
                <p className="fd-big" style={{ fontSize: 'clamp(40px, 7vw, 100px)' }}>“₹____ + GST. Let me know.”</p>
                <p style={{ margin: '18px 0 0', fontSize: 19, maxWidth: 560 }}>One number in a message. No working, no way to say yes except another message, and nothing that records whether it was ever opened.</p>
              </>
            ) : (
              <>
                <p className="fd-big" style={{ fontSize: 'clamp(40px, 7vw, 100px)' }}>Every line. One link. One answer.</p>
                <p style={{ margin: '18px 0 0', fontSize: 19, maxWidth: 560 }}>Stock, machining, finish, inspection, overheads and margin, each with its basis. Your customer opens the link, accepts or declines, and that answer is final.</p>
              </>
            )}
          </div>
        </section>

        <section id="moves" aria-label="Four moves">
          <div style={{ padding: '0 clamp(18px, 4vw, 56px) 22px', display: 'flex', alignItems: 'flex-end', justifyContent: 'space-between', gap: 16, flexWrap: 'wrap' }}>
            <h2 className="fd-big" style={{ fontSize: 'clamp(48px, 9vw, 130px)' }}>Four moves.</h2>
            <div style={{ display: 'flex', gap: 10 }}>
              <button className="fd-q" aria-label="Previous panel" onClick={() => scrollPanels(-1)} style={{ minWidth: 64 }}>←</button>
              <button className="fd-q" aria-label="Next panel" onClick={() => scrollPanels(1)} style={{ minWidth: 64 }}>→</button>
            </div>
          </div>
          <div ref={snap} className="fd-snap" tabIndex={0} aria-label="Scroll sideways through the four moves">
            {MOVES.map(([n, t, d], i) => (
              <article key={n} className="fd-panel" style={{ background: i % 2 ? '#fff' : BONE }}>
                <p className="fd-big" style={{ fontSize: 'clamp(110px, 20vw, 240px)', color: i === 3 ? HOT : BLACK, WebkitTextStroke: i === 3 ? `3px ${BLACK}` : 0 }}>{n}</p>
                <div>
                  <h3 className="fd-big" style={{ fontSize: 'clamp(44px, 6vw, 84px)' }}>{t}</h3>
                  <p style={{ margin: '12px 0 0', fontSize: 19, maxWidth: 440 }}>{d}</p>
                </div>
              </article>
            ))}
          </div>
        </section>

        <section id="price" style={{ padding: 'clamp(56px, 8vw, 110px) clamp(18px, 4vw, 56px)', background: BLACK, color: BONE, marginTop: 64 }}>
          <p className="fd-mono" style={{ margin: 0, fontWeight: 700, letterSpacing: '.08em', color: HOT }}>THE PRICE MACHINE</p>
          <h2 className="fd-big" style={{ fontSize: 'clamp(48px, 9vw, 130px)', margin: '14px 0 28px' }}>Order more.<br />Pay less each.</h2>
          <div role="group" aria-label="Order quantity" style={{ display: 'flex', flexWrap: 'wrap', gap: 14 }}>
            {QTYS.map((q) => (
              <button key={q} className="fd-q" aria-pressed={qty === q} onClick={() => setQty(q)}>{q}</button>
            ))}
          </div>
          <p className="fd-big" style={{ fontSize: 'clamp(84px, 20vw, 300px)', color: HOT, marginTop: 28 }} aria-live="polite" aria-label={`${qty} ${qty === 1 ? 'piece' : 'pieces'}, ${inr(lookup('al6061', 'asm', qty).unit, 2)} each`}>
            {inr(unit, 2)}
          </p>
          <p className="fd-mono" style={{ margin: '8px 0 0', fontSize: 15 }}>EACH · {qty} {qty === 1 ? 'PIECE' : 'PIECES'} · BEFORE GST · SAMPLE BRACKET, ALUMINIUM 6061</p>
          <p style={{ margin: '14px 0 0', maxWidth: 560, color: '#CFC9BA' }}>Setup, programming and the material minimum are charged once per order, so each piece carries less of them.</p>
          <div style={{ marginTop: 18, color: '#CFC9BA' }}><SimBadge>Measured on the real engine</SimBadge></div>
        </section>

        <section id="start" style={{ background: HOT, borderTop: `3px solid ${BLACK}`, padding: 'clamp(56px, 8vw, 120px) clamp(18px, 4vw, 56px) 140px' }}>
          <h2 className="fd-big" style={{ fontSize: 'clamp(64px, 14vw, 220px)' }}>Free on<br />the sample.</h2>
          <p style={{ margin: '24px 0 0', fontSize: 'clamp(18px, 2vw, 24px)', fontWeight: 500, maxWidth: 620 }}>₹1,999 a month when you quote your own STEP and STL files.</p>
          <div style={{ marginTop: 32, display: 'flex', gap: 18, flexWrap: 'wrap' }}>
            <Link to="/signup" className="fd-btn alt">Create your workspace</Link>
            <Link to="/login" className="fd-btn alt">Sign in</Link>
          </div>
        </section>
      </main>
      <LabSwitcher current="bold" />
    </div>
  );
}
