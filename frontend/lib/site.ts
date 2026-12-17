/** Site-wide facts used by metadata and the legal pages. */
export const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL
  || (process.env.VERCEL_PROJECT_PRODUCTION_URL && `https://${process.env.VERCEL_PROJECT_PRODUCTION_URL}`) // set by Vercel at build time
  || 'http://localhost:3000').replace(/\/$/, '');
export const SITE_NAME = 'CryptoSentinel';
export const SITE_TAGLINE = 'Crypto market data and transparent forecasts';
export const SITE_DESCRIPTION =
  'Real cryptocurrency market data with source and freshness, indicators, risk analytics and machine-learning forecasts evaluated out of sample against naive baselines. Research and education, not investment advice.';
export const LEGAL_LAST_UPDATED = '24 October 2026';

export function pageMetadata({ title, description, path }: { title: string; description: string; path: string }) {
  return {
    title,
    description,
    alternates: { canonical: path },
    openGraph: { type: 'website' as const, siteName: SITE_NAME, url: path, title: `${title} · ${SITE_NAME}`, description },
  };
}
