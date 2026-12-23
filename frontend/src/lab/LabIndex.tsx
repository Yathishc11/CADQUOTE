import { Link } from 'react-router-dom';
import { LAB_CONCEPTS, useFonts, useLabMeta } from './labKit';

const BLURBS: Record<string, { line: string; strength: string; palette: string[] }> = {
  future: {
    line: 'A 3D part is machined into view as you scroll, and the price builds beside it.',
    strength: 'First impression · 3D · cinematic',
    palette: ['#05070A', '#5BE3FF', '#FFB454'],
  },
  minimal: {
    line: 'An editorial page where the quote itself is the typography. Hover any line to see its working.',
    strength: 'Credibility · clarity · calm',
    palette: ['#F4EFE6', '#1B1A17', '#A63D2F'],
  },
  interactive: {
    line: 'Quote the sample part end to end in the page: configure, price, share, customer accepts.',
    strength: 'Product clarity · conversion',
    palette: ['#F6F7F9', '#1D4ED8', '#101828'],
  },
  bold: {
    line: 'Oversized type, a vertical index and a tape of real line items. Built to be remembered.',
    strength: 'Differentiation · brand',
    palette: ['#EDE8DC', '#111111', '#FF4A1C'],
  },
  investor: {
    line: 'Problem, solution, defensibility and business model, with every unverified figure left as a visible placeholder.',
    strength: 'Investor appeal · honesty',
    palette: ['#0E1626', '#E8ECF4', '#7BD3A8'],
  },
};

export default function LabIndex() {
  useLabMeta('Homepage concepts');
  useFonts('https://fonts.googleapis.com/css2?family=Inter+Tight:wght@500;600;700&family=IBM+Plex+Mono:wght@400;500&display=swap');
  return (
    <div style={{ minHeight: '100vh', background: '#F6F5F2', color: '#14171C', fontFamily: "'Inter Tight', system-ui, sans-serif" }}>
      <header style={{ maxWidth: 1180, margin: '0 auto', padding: '56px 24px 24px' }}>
        <p style={{ margin: 0, fontFamily: "'IBM Plex Mono', monospace", fontSize: 13, letterSpacing: '0.08em', color: '#5E636B' }}>
          FORGEQUOTE LAB · PROTOTYPES, NOT PRODUCTION
        </p>
        <h1 style={{ margin: '12px 0 0', fontSize: 'clamp(36px, 6vw, 64px)', lineHeight: 1.04, letterSpacing: '-0.02em' }}>
          Five ways to introduce ForgeQuote.
        </h1>
        <p style={{ margin: '16px 0 0', maxWidth: 720, fontSize: 18, lineHeight: 1.55, color: '#4A4F57' }}>
          Open each one, then use the switcher at the bottom of every page to move between them. They share nothing but the real product facts and the real measured prices from the sample part.
        </p>
      </header>

      <main style={{ maxWidth: 1180, margin: '0 auto', padding: '16px 24px 120px' }}>
        <ul style={{ listStyle: 'none', margin: 0, padding: 0, display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: 20 }}>
          {LAB_CONCEPTS.map((c) => {
            const b = BLURBS[c.path];
            return (
              <li key={c.path}>
                <Link
                  to={`/lab/${c.path}`}
                  style={{ display: 'block', height: '100%', boxSizing: 'border-box', textDecoration: 'none', color: 'inherit', background: '#fff', border: '1px solid #E2DFD8', borderRadius: 18, padding: 24, transition: 'transform .2s, box-shadow .2s' }}
                  onMouseEnter={(e) => { e.currentTarget.style.transform = 'translateY(-4px)'; e.currentTarget.style.boxShadow = '0 18px 36px -22px rgba(20,23,28,.4)'; }}
                  onMouseLeave={(e) => { e.currentTarget.style.transform = 'none'; e.currentTarget.style.boxShadow = 'none'; }}
                >
                  <div style={{ display: 'flex', gap: 6, marginBottom: 18 }} aria-hidden="true">
                    {b.palette.map((col) => (
                      <span key={col} style={{ width: 28, height: 28, borderRadius: 8, background: col, border: '1px solid rgba(0,0,0,.12)' }} />
                    ))}
                  </div>
                  <p style={{ margin: 0, fontFamily: "'IBM Plex Mono', monospace", fontSize: 12, letterSpacing: '0.08em', color: '#5E636B' }}>CONCEPT {c.key}</p>
                  <h2 style={{ margin: '6px 0 10px', fontSize: 26, letterSpacing: '-0.01em' }}>{c.name}</h2>
                  <p style={{ margin: 0, color: '#4A4F57', lineHeight: 1.5 }}>{b.line}</p>
                  <p style={{ margin: '16px 0 0', fontSize: 13, fontWeight: 600, color: '#1D4ED8' }}>{b.strength}</p>
                </Link>
              </li>
            );
          })}
        </ul>

        <section aria-labelledby="honest" style={{ marginTop: 48, background: '#fff', border: '1px solid #E2DFD8', borderRadius: 18, padding: 28 }}>
          <h2 id="honest" style={{ margin: 0, fontSize: 22 }}>How to read these</h2>
          <ul style={{ margin: '12px 0 0', paddingLeft: 20, color: '#4A4F57', lineHeight: 1.7 }}>
            <li><strong>Simulated</strong> means the page looks prices up from a table measured on the real engine. It is not a live call and it does not store anything.</li>
            <li><strong>[Placeholder]</strong> marks a fact the business has not supplied: customers, traction, market size, testimonials. None are invented.</li>
            <li>Only the product's real capabilities are claimed. Features still on the roadmap are marked as such.</li>
          </ul>
        </section>
      </main>
    </div>
  );
}
