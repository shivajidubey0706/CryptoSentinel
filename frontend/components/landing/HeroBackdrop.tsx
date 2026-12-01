'use client';

// Layered, decorative hero background. Nothing here is market data: the
// waveform is a smooth abstract curve and the network is a fixed motif.
//   1. navy base (from .app-bg)          4. signal network: nodes + travelling pulses
//   2. drifting blue/cyan/violet light   5. floating coins (CoinField)
//   3. perspective grid                  6. looping waveform
// All motion is CSS transform/opacity. Layers sit at three parallax depths
// driven by --hero-progress (scroll, set by ScrollEffects) and --px/--py
// (pointer, desktop with a fine pointer only, one update per frame). The
// whole backdrop pauses when off-screen or when the tab is hidden, and is
// static with prefers-reduced-motion.

import { useEffect, useRef, useState } from 'react';
import { cn } from '@/components/ui';
import { CoinField } from '@/components/motion/CoinField';

const NODES: [number, number][] = [[90, 120], [230, 60], [360, 170], [520, 90], [660, 210], [800, 120], [940, 60], [1080, 180], [300, 300], [760, 320], [1010, 330], [140, 260]];
const LINKS: [number, number, boolean][] = [[0, 1, true], [1, 2, false], [2, 3, true], [3, 4, false], [4, 5, true], [5, 6, false], [6, 7, true], [2, 8, false], [4, 9, true], [7, 10, false], [0, 11, false], [11, 8, true], [9, 10, false]];

// two identical periods so translateX(-50%) loops without a seam
function wavePath(width: number, h: number) {
  const pts: string[] = [];
  for (let x = 0; x <= width; x += 8) {
    const t = (x / width) * Math.PI * 2;
    const y = h / 2 + Math.sin(t * 3) * h * 0.18 + Math.sin(t * 7 + 1) * h * 0.08 + Math.sin(t * 13 + 2) * h * 0.04;
    pts.push(`${x === 0 ? 'M' : 'L'}${x},${y.toFixed(1)}`);
  }
  return pts.join('');
}
const WAVE = wavePath(1200, 140);

export function HeroBackdrop() {
  const ref = useRef<HTMLDivElement>(null);
  const [paused, setPaused] = useState(false);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    let visible = true;
    const sync = () => setPaused(!visible || document.visibilityState === 'hidden');
    const io = typeof IntersectionObserver === 'undefined' ? null : new IntersectionObserver(e => { visible = e.some(x => x.isIntersecting); sync(); });
    io?.observe(el);
    document.addEventListener('visibilitychange', sync);

    // pointer parallax: desktop, fine pointer, motion allowed
    const fine = window.matchMedia('(pointer: fine) and (min-width: 900px)').matches;
    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    let frame = 0, px = 0, py = 0;
    const onMove = (e: PointerEvent) => {
      px = (e.clientX / window.innerWidth) * 2 - 1;
      py = (e.clientY / window.innerHeight) * 2 - 1;
      if (!frame) frame = requestAnimationFrame(() => {
        frame = 0;
        el.style.setProperty('--px', px.toFixed(3));
        el.style.setProperty('--py', py.toFixed(3));
      });
    };
    if (fine && !still) window.addEventListener('pointermove', onMove, { passive: true });
    return () => {
      io?.disconnect();
      document.removeEventListener('visibilitychange', sync);
      window.removeEventListener('pointermove', onMove);
      if (frame) cancelAnimationFrame(frame);
    };
  }, []);

  return (
    <div ref={ref} aria-hidden className={cn('hero-backdrop', paused && 'is-paused')}>
      <div className="hero-orb o1" />
      <div className="hero-orb o2" />
      <div className="hero-orb o3" />
      <div className="hero-layer depth-1"><div className="hero-grid-3d" /></div>
      <div className="hero-layer depth-2 hidden md:block">
        <svg className="signal-net absolute inset-x-0 top-[6%] mx-auto h-[380px] w-full max-w-[1180px]" viewBox="0 0 1180 380" preserveAspectRatio="xMidYMid slice">
          {LINKS.map(([a, b, travel], i) => (
            <g key={i}>
              <line x1={NODES[a][0]} y1={NODES[a][1]} x2={NODES[b][0]} y2={NODES[b][1]} />
              {travel && <line className="travel" x1={NODES[a][0]} y1={NODES[a][1]} x2={NODES[b][0]} y2={NODES[b][1]} style={{ animationDelay: `${-i * 1.3}s` }} />}
            </g>
          ))}
          {NODES.map(([x, y], i) => <circle key={i} cx={x} cy={y} r={2.4} style={{ animationDelay: `${-i * 0.7}s` }} />)}
        </svg>
      </div>
      <div className="hero-layer depth-3"><CoinField /></div>
      <div className="hero-wave">
        <svg viewBox="0 0 2400 140" preserveAspectRatio="none">
          <defs>
            <linearGradient id="wave-stroke" x1="0" x2="1">
              <stop offset="0" stopColor="var(--accent)" stopOpacity="0" />
              <stop offset="0.25" stopColor="var(--accent)" stopOpacity="0.7" />
              <stop offset="0.5" stopColor="var(--cyan)" stopOpacity="0.7" />
              <stop offset="0.75" stopColor="var(--violet)" stopOpacity="0.6" />
              <stop offset="1" stopColor="var(--violet)" stopOpacity="0" />
            </linearGradient>
          </defs>
          <path d={WAVE} fill="none" stroke="url(#wave-stroke)" strokeWidth="1.6" />
          <path d={WAVE} transform="translate(1200 0)" fill="none" stroke="url(#wave-stroke)" strokeWidth="1.6" />
        </svg>
      </div>
    </div>
  );
}
