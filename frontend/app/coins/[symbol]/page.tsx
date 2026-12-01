import { notFound } from 'next/navigation';
import { CoinDetailView } from '@/components/market/CoinDetailView';
import { pageMetadata } from '@/lib/site';

// Symbols are validated by the backend; this only rejects obviously bad input early.
const SYMBOL = /^[A-Za-z0-9]{2,10}$/;

export async function generateMetadata({ params }: { params: Promise<{ symbol: string }> }) {
  const { symbol } = await params;
  const s = symbol.toUpperCase();
  return pageMetadata({ title: `${s} price, chart and risk`, description: `${s} daily candles, indicators, risk analytics and model forecasts.`, path: `/coins/${s}` });
}

export default async function CoinPage({ params }: { params: Promise<{ symbol: string }> }) {
  const { symbol } = await params;
  if (!SYMBOL.test(symbol)) notFound();
  return <CoinDetailView symbol={symbol.toUpperCase()} />;
}
