'use client';

// Site-wide decorative background, mounted once in the layout.
//   base   navy + faint grid (static)
//   lights two large soft blue/cyan fields drifting very slowly
//   motif  one quiet SVG motif per section of the site, kept towards the
//          edges (radial mask) so tables and charts in the centre stay clean;
//          cross-fades when you move to another section
// Nothing here is data: lines are smooth abstract curves with no axes,
// values or labels. Everything is aria-hidden and pointer-events:none, uses
// CSS transform/opacity/dash animations only (no JS frame loop), pauses while
// the tab is hidden and is static with prefers-reduced-motion. The motif drifts
// a few pixels with page scroll (--page-progress, from ScrollEffects).

import { usePathname } from 'next/navigation';
import { useEffect, useState } from 'react';
import { CoinField } from '@/components/motion/CoinField';
import { cn } from '@/components/ui';

type Motif = 'home' | 'market' | 'forecast' | 'network' | 'flow' | 'telemetry' | 'coins';

export function motifFor(path: string | null): Motif {
  const p = path ?? '/';
  if (p === '/') return 'home';
  if (p.startsWith('/markets') || p.startsWith('/coins')) return 'market';
  if (p.startsWith('/predictions')) return 'forecast';
  if (p.startsWith('/models')) return 'network';
  if (p.startsWith('/research') || p.startsWith('/methodology') || p.startsWith('/help') || p.startsWith('/risk')) return 'flow';
  if (p.startsWith('/status')) return 'telemetry';
  return 'coins'; // sign-in, sign-up, password reset, watchlist, account, legal pages
}

// ── deterministic geometry (computed once at module load, never per render) ──
function curve(width: number, y0: number, amp: number, k: number, phase: number) {
  const pts: string[] = [];
  for (let x = 0; x <= width; x += 12) {
    const t = (x / width) * Math.PI * 2;
    const y = y0 + Math.sin(t * k + phase) * amp + Math.sin(t * (k * 2 + 1) + phase * 2) * amp * 0.35;
    pts.push(`${x === 0 ? 'M' : 'L'}${x},${y.toFixed(1)}`);
  }
  return pts.join('');
}
const MARKET_LINES = [curve(1440, 150, 26, 2, 0.4), curve(1440, 760, 34, 3, 1.7), curve(1440, 820, 18, 5, 2.9)];
const NET_NODES: [number, number][] = [[70, 120], [190, 60], [260, 210], [120, 330], [60, 520], [210, 640], [110, 790], [300, 860],
  [1330, 90], [1240, 200], [1380, 300], [1190, 380], [1350, 520], [1230, 650], [1390, 760], [1150, 840], [640, 40], [820, 870]];
const NET_LINKS: [number, number][] = [[0, 1], [1, 2], [0, 3], [2, 3], [3, 4], [4, 5], [5, 6], [6, 7], [8, 9], [9, 10], [9, 11], [10, 12], [11, 12], [12, 13], [13, 14], [14, 15], [1, 16], [16, 8], [7, 17], [17, 15]];
const FLOW_ROWS = [110, 300, 600, 800];
const FLOW_COLS = [140, 1300];
const TELE_ROWS = [130, 240, 690, 790];

function MotifSvg({ motif }: { motif: Exclude<Motif, 'home' | 'coins'> }) {
  return (
    <svg className="site-motif-svg" viewBox="0 0 1440 900" preserveAspectRatio="xMidYMid slice">
      {motif === 'market' && (
        <g className="m-market">
          <g className="drift-x">
            {MARKET_LINES.map((d, i) => <path key={i} d={d} className={`m-line l${i}`} />)}
            {MARKET_LINES.map((d, i) => <path key={`b${i}`} d={d} transform="translate(1440 0)" className={`m-line l${i}`} />)}
          </g>
          {Array.from({ length: 9 }, (_, i) => <line key={i} x1={160 * i + 40} x2={160 * i + 40} y1={0} y2={900} className="m-tick" />)}
        </g>
      )}
      {motif === 'forecast' && (
        <g className="m-forecast">
          {/* a fan of soft bands from the lower-left edge: uncertainty-inspired, no axis, no values */}
          <g className="breathe">
            <path d="M-20,700 C 300,690 700,560 1460,330 L 1460,980 C 700,900 300,760 -20,720 Z" className="band b0" />
            <path d="M-20,705 C 300,700 700,620 1460,470 L 1460,860 C 700,820 300,740 -20,715 Z" className="band b1" />
            <path d="M-20,710 C 320,708 720,680 1460,620" className="center" />
          </g>
          <path d="M1460,120 C 1100,140 900,90 600,-20" className="center faint" />
        </g>
      )}
      {motif === 'network' && (
        <g className="m-network">
          {NET_LINKS.map(([a, b], i) => <line key={i} x1={NET_NODES[a][0]} y1={NET_NODES[a][1]} x2={NET_NODES[b][0]} y2={NET_NODES[b][1]} className={i % 3 === 0 ? 'link travel' : 'link'} style={{ animationDelay: `${-i * 1.1}s` }} />)}
          {NET_NODES.map(([x, y], i) => <circle key={i} cx={x} cy={y} r={2.6} className="node" style={{ animationDelay: `${-i * 0.6}s` }} />)}
        </g>
      )}
      {motif === 'flow' && (
        <g className="m-flow">
          {FLOW_ROWS.map(y => <line key={`r${y}`} x1={0} x2={1440} y1={y} y2={y} className="rail" />)}
          {FLOW_COLS.map(x => <line key={`c${x}`} x1={x} x2={x} y1={0} y2={900} className="rail" />)}
          {FLOW_ROWS.map((y, i) => <line key={`p${y}`} x1={0} x2={1440} y1={y} y2={y} className="packet" style={{ animationDelay: `${-i * 2.3}s`, animationDuration: `${11 + i * 2}s` }} />)}
          {FLOW_COLS.map((x, i) => <line key={`q${x}`} x1={x} x2={x} y1={0} y2={900} className="packet v" style={{ animationDelay: `${-i * 3.1}s` }} />)}
        </g>
      )}
      {motif === 'telemetry' && (
        <g className="m-telemetry">
          {TELE_ROWS.map((y, i) => (
            <g key={y}>
              <line x1={0} x2={1440} y1={y} y2={y} className="trace" />
              {Array.from({ length: 6 }, (_, j) => <rect key={j} x={120 + j * 240 + (i % 2) * 120} y={y - 2.5} width={5} height={5} className="blip" style={{ animationDelay: `${-(i * 6 + j) * 0.45}s` }} />)}
            </g>
          ))}
          <rect x={0} y={0} width={160} height={900} className="scan" />
        </g>
      )}
    </svg>
  );
}

export function SiteBackdrop() {
  const motif = motifFor(usePathname());
  const [hidden, setHidden] = useState(false);
  useEffect(() => {
    const sync = () => setHidden(document.visibilityState === 'hidden');
    document.addEventListener('visibilitychange', sync);
    return () => document.removeEventListener('visibilitychange', sync);
  }, []);

  return (
    <div aria-hidden className={cn('app-bg site-bg', `bg-${motif}`, hidden && 'is-paused')}>
      <div className="site-lights" />
      {motif !== 'home' && (
        // keyed: a new section's motif mounts and fades in
        <div key={motif} className="site-motif">
          {motif === 'coins' ? <CoinField density="light" /> : <MotifSvg motif={motif} />}
        </div>
      )}
    </div>
  );
}
