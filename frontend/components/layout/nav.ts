export const NAV = [
  { href: '/markets', label: 'Markets' },
  { href: '/predictions', label: 'Predictions' },
  { href: '/models', label: 'Models' },
  { href: '/research', label: 'Research' },
  { href: '/status', label: 'Status' },
] as const;

export const FOOTER_LINKS = [
  { href: '/help', label: 'Help & methodology' },
  { href: '/methodology', label: 'Sentiment study' },
  { href: '/risk', label: 'Risk disclosure' },
  { href: '/privacy', label: 'Privacy' },
  { href: '/terms', label: 'Terms' },
] as const;

export function isActive(pathname: string | null, href: string) {
  if (!pathname) return false;
  if (href === '/') return pathname === '/';
  if (href === '/markets') return pathname.startsWith('/markets') || pathname.startsWith('/coins');
  return pathname.startsWith(href);
}
