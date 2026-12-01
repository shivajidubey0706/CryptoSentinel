'use client';

// One passive scroll listener for the whole site, throttled to one update per
// animation frame. It writes two CSS variables on <html> and never causes a
// React render:
//   --page-progress  0…1 through the whole page (drives the progress bar)
//   --hero-progress  0…1 over the first viewport height (fades and settles
//                    the hero backdrop as you scroll into the data sections)
// Scrolling itself is never intercepted. The bar is hidden when the page is
// too short to scroll.

import { usePathname } from 'next/navigation';
import { useEffect, useRef } from 'react';

export function ScrollEffects() {
  const bar = useRef<HTMLDivElement>(null);
  const pathname = usePathname();

  useEffect(() => {
    const root = document.documentElement;
    let frame = 0;
    const update = () => {
      frame = 0;
      const max = root.scrollHeight - window.innerHeight;
      const y = window.scrollY;
      root.style.setProperty('--page-progress', max > 0 ? Math.min(1, Math.max(0, y / max)).toFixed(4) : '0');
      root.style.setProperty('--hero-progress', Math.min(1, y / Math.max(1, window.innerHeight)).toFixed(4));
      root.style.setProperty('--sbw', `${window.innerWidth - root.clientWidth}px`); // scrollbar width, for full-bleed layers
      if (bar.current) bar.current.hidden = max < 120;
    };
    const schedule = () => { if (!frame) frame = requestAnimationFrame(update); };
    update();
    window.addEventListener('scroll', schedule, { passive: true });
    window.addEventListener('resize', schedule, { passive: true });
    // content that loads later (tables, charts) changes the page height
    const ro = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(schedule);
    ro?.observe(document.body);
    return () => {
      window.removeEventListener('scroll', schedule);
      window.removeEventListener('resize', schedule);
      ro?.disconnect();
      if (frame) cancelAnimationFrame(frame);
    };
  }, [pathname]);

  return <div ref={bar} className="scroll-progress" aria-hidden hidden />;
}
