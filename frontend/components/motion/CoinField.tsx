'use client';

// Decorative background of slowly drifting coins. Pure CSS transforms (GPU
// composited, no JS per frame); a dozen elements at most. The drift pauses
// while the field is off-screen or the tab is hidden, and stops entirely with
// prefers-reduced-motion (see globals.css). The glyphs are the Unicode
// currency signs for bitcoin (₿) and ether (Ξ), not trademarked logos.

import { useEffect, useRef, useState } from 'react';
import { cn } from '@/components/ui';

type CoinSpec = { x: number; y: number; size: number; glyph: string; dur: number; delay: number; dx: number; dy: number; r0: number; r1: number; op: number; wide?: boolean };

const COINS: CoinSpec[] = [
  { x: 6, y: 18, size: 54, glyph: '₿', dur: 19, delay: -4, dx: 14, dy: -30, r0: -10, r1: 8, op: 0.2 },
  { x: 16, y: 68, size: 30, glyph: 'Ξ', dur: 23, delay: -9, dx: -10, dy: -22, r0: 6, r1: -12, op: 0.16 },
  { x: 27, y: 34, size: 18, glyph: '', dur: 17, delay: -2, dx: 8, dy: 18, r0: 0, r1: 20, op: 0.14, wide: true },
  { x: 74, y: 22, size: 44, glyph: 'Ξ', dur: 21, delay: -7, dx: -16, dy: 26, r0: 8, r1: -10, op: 0.18 },
  { x: 88, y: 58, size: 62, glyph: '₿', dur: 26, delay: -12, dx: 12, dy: -34, r0: -6, r1: 12, op: 0.15 },
  { x: 64, y: 74, size: 22, glyph: '', dur: 18, delay: -5, dx: -8, dy: -16, r0: 0, r1: -18, op: 0.13 },
  { x: 47, y: 10, size: 16, glyph: '', dur: 15, delay: -3, dx: 10, dy: 14, r0: 0, r1: 16, op: 0.12, wide: true },
  { x: 95, y: 12, size: 26, glyph: '₿', dur: 22, delay: -11, dx: -6, dy: 20, r0: 4, r1: -8, op: 0.14, wide: true },
  { x: 3, y: 86, size: 36, glyph: '', dur: 24, delay: -6, dx: 14, dy: -18, r0: -4, r1: 14, op: 0.12, wide: true },
];

function Coin({ size, glyph }: { size: number; glyph: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 48 48" aria-hidden>
      <circle cx="24" cy="24" r="22" fill="currentColor" fillOpacity="0.1" stroke="currentColor" strokeWidth="1.6" />
      <circle cx="24" cy="24" r="17" fill="none" stroke="currentColor" strokeWidth="1" strokeDasharray="2 3" strokeOpacity="0.8" />
      {glyph ? (
        <text x="24" y="31" textAnchor="middle" fontSize="20" fontWeight="700" fill="currentColor" fontFamily="ui-sans-serif, system-ui, sans-serif">{glyph}</text>
      ) : (
        <path d="M24 13 32 24 24 35 16 24Z" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" />
      )}
    </svg>
  );
}

export function CoinField({ className, density = 'full' }: { className?: string; density?: 'full' | 'light' }) {
  const ref = useRef<HTMLDivElement>(null);
  const [paused, setPaused] = useState(false);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    let onScreen = true;
    const update = () => setPaused(!onScreen || document.visibilityState === 'hidden');
    const io = typeof IntersectionObserver === 'undefined' ? null : new IntersectionObserver(entries => {
      onScreen = entries.some(e => e.isIntersecting);
      update();
    });
    io?.observe(el);
    document.addEventListener('visibilitychange', update);
    return () => {
      io?.disconnect();
      document.removeEventListener('visibilitychange', update);
    };
  }, []);

  const coins = density === 'light' ? COINS.filter((_, i) => i % 2 === 0) : COINS;
  return (
    <div ref={ref} aria-hidden className={cn('coin-field', paused && 'is-paused', className)}>
      {coins.map((c, i) => (
        <span key={i} className={cn('coin', c.wide && 'hidden sm:block')}
          style={{ left: `${c.x}%`, top: `${c.y}%`, ['--dur' as string]: `${c.dur}s`, ['--delay' as string]: `${c.delay}s`,
            ['--dx' as string]: `${c.dx}px`, ['--dy' as string]: `${c.dy}px`, ['--r0' as string]: `${c.r0}deg`, ['--r1' as string]: `${c.r1}deg`, ['--op' as string]: c.op }}>
          <Coin size={c.size} glyph={c.glyph} />
        </span>
      ))}
    </div>
  );
}
