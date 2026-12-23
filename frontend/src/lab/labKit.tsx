import { useCallback, useEffect, useRef, useState, type CSSProperties, type ReactNode, type RefObject } from 'react';
import { Link } from 'react-router-dom';

/** Rupee formatting with Indian digit grouping. */
export const inr = (n: number, decimals = 0): string =>
  '₹' + n.toLocaleString('en-IN', { minimumFractionDigits: decimals, maximumFractionDigits: decimals });

const REDUCED = '(prefers-reduced-motion: reduce)';

/** Live value of the OS "reduce motion" setting. */
export function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState(() => (typeof window !== 'undefined' ? window.matchMedia(REDUCED).matches : false));
  useEffect(() => {
    const mq = window.matchMedia(REDUCED);
    const onChange = () => setReduced(mq.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);
  return reduced;
}

/** True once the element has entered the viewport (and stays true). */
export function useReveal<T extends HTMLElement>(threshold = 0.15): [RefObject<T>, boolean] {
  const ref = useRef<T>(null);
  const reduced = usePrefersReducedMotion();
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el || reduced || typeof IntersectionObserver === 'undefined') {
      setSeen(true);
      return;
    }
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          setSeen(true);
          io.disconnect();
        }
      },
      { threshold },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [reduced, threshold]);
  return [ref, seen || reduced];
}

/** Fades and lifts its children in when scrolled into view. */
export function Reveal({
  children,
  delay = 0,
  style,
  className,
}: {
  children: ReactNode;
  delay?: number;
  style?: CSSProperties;
  className?: string;
}) {
  const [ref, seen] = useReveal<HTMLDivElement>();
  return (
    <div
      ref={ref}
      className={className}
      style={{
        opacity: seen ? 1 : 0,
        transform: seen ? 'none' : 'translateY(24px)',
        transition: `opacity 700ms cubic-bezier(.2,.7,.2,1) ${delay}ms, transform 700ms cubic-bezier(.2,.7,.2,1) ${delay}ms`,
        ...style,
      }}
    >
      {children}
    </div>
  );
}

/**
 * Scroll progress (0..1) of a tall section: 0 when its top reaches the top of
 * the viewport, 1 when its bottom reaches the bottom. Quantised to keep renders
 * cheap; callers needing every frame should read the ref instead.
 */
export function useSectionProgress<T extends HTMLElement>(): [RefObject<T>, number, RefObject<number>] {
  const ref = useRef<T>(null);
  const live = useRef(0);
  const [stepped, setStepped] = useState(0);
  const frame = useRef(0);
  const compute = useCallback(() => {
    const el = ref.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    const span = Math.max(r.height - window.innerHeight, 1);
    const p = Math.min(Math.max(-r.top / span, 0), 1);
    live.current = p;
    setStepped(Math.round(p * 200) / 200);
  }, []);
  useEffect(() => {
    const onScroll = () => {
      cancelAnimationFrame(frame.current);
      frame.current = requestAnimationFrame(compute);
    };
    compute();
    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', onScroll);
    return () => {
      cancelAnimationFrame(frame.current);
      window.removeEventListener('scroll', onScroll);
      window.removeEventListener('resize', onScroll);
    };
  }, [compute]);
  return [ref, stepped, live];
}

/** Loads a Google Fonts stylesheet for the page's lifetime. */
export function useFonts(href: string): void {
  useEffect(() => {
    const link = document.createElement('link');
    link.rel = 'stylesheet';
    link.href = href;
    document.head.appendChild(link);
    return () => {
      document.head.removeChild(link);
    };
  }, [href]);
}

/** Sets the tab title and keeps prototypes out of search engines. */
export function useLabMeta(title: string): void {
  useEffect(() => {
    const previous = document.title;
    document.title = `${title} · ForgeQuote Lab`;
    const meta = document.createElement('meta');
    meta.name = 'robots';
    meta.content = 'noindex,nofollow';
    document.head.appendChild(meta);
    window.scrollTo(0, 0);
    return () => {
      document.title = previous;
      document.head.removeChild(meta);
    };
  }, [title]);
}

/** Scoped CSS for one concept (keyframes, hover states). */
export function ScopedCss({ css }: { css: string }) {
  return <style>{css}</style>;
}

/** Marks a demo as a simulation of the real engine rather than a live call. */
export function SimBadge({ children = 'Simulated from measured engine output' }: { children?: ReactNode }) {
  return (
    <span
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: 6,
        fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace',
        fontSize: 11,
        letterSpacing: '0.04em',
        textTransform: 'uppercase',
        padding: '4px 9px',
        borderRadius: 999,
        border: '1px dashed currentColor',
        opacity: 0.85,
      }}
    >
      <span aria-hidden="true">◌</span>
      {children}
    </span>
  );
}

/** A visible slot for a fact the business has not supplied. Never invent it. */
export function Placeholder({ label, children }: { label: string; children?: ReactNode }) {
  return (
    <div
      style={{
        border: '2px dashed currentColor',
        borderRadius: 12,
        padding: '14px 16px',
        opacity: 0.8,
        fontSize: 14,
        lineHeight: 1.5,
      }}
    >
      <strong style={{ letterSpacing: '0.06em', textTransform: 'uppercase', fontSize: 12 }}>[Placeholder] {label}</strong>
      {children ? <div style={{ marginTop: 4 }}>{children}</div> : null}
    </div>
  );
}

export const LAB_CONCEPTS = [
  { path: 'future', key: 'A', name: 'The Future Is Here' },
  { path: 'minimal', key: 'B', name: 'Minimalist Powerhouse' },
  { path: 'interactive', key: 'C', name: 'Interactive Product' },
  { path: 'bold', key: 'D', name: 'Bold Disruptor' },
  { path: 'investor', key: 'E', name: 'Investor Experience' },
] as const;

/** Floating switcher so the five concepts can be compared side by side. */
export function LabSwitcher({ current }: { current: string }) {
  return (
    <nav
      aria-label="Compare homepage concepts"
      style={{
        position: 'fixed',
        right: 14,
        bottom: 14,
        zIndex: 1000,
        display: 'flex',
        alignItems: 'center',
        gap: 2,
        padding: 4,
        borderRadius: 999,
        background: 'rgba(15,17,21,0.92)',
        color: '#fff',
        boxShadow: '0 10px 30px rgba(0,0,0,0.35)',
        font: '600 13px/1 system-ui, sans-serif',
        maxWidth: 'calc(100vw - 28px)',
      }}
    >
      <Link to="/lab" style={{ color: '#fff', textDecoration: 'none', padding: '12px 14px', minHeight: 44, display: 'inline-flex', alignItems: 'center' }}>
        ← Lab
      </Link>
      {LAB_CONCEPTS.map((c) => (
        <Link
          key={c.path}
          to={`/lab/${c.path}`}
          title={c.name}
          aria-label={`Concept ${c.key}: ${c.name}`}
          aria-current={current === c.path ? 'page' : undefined}
          style={{
            color: current === c.path ? '#0F1115' : '#fff',
            background: current === c.path ? '#fff' : 'transparent',
            textDecoration: 'none',
            minWidth: 44,
            minHeight: 44,
            borderRadius: 999,
            display: 'inline-flex',
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          {c.key}
        </Link>
      ))}
    </nav>
  );
}
