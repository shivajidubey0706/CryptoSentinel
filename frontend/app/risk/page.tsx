import { LegalPage } from '@/components/legal/LegalPage';
import { pageMetadata } from '@/lib/site';

export const metadata = pageMetadata({
  title: 'Risk disclosure',
  description: 'Crypto assets are highly volatile. CryptoSentinel provides research information, not investment advice.',
  path: '/risk',
});

export default function RiskPage() {
  return (
    <LegalPage
      title="Risk disclosure"
      summary={<p className="!mt-0"><strong>CryptoSentinel does not give investment, financial, tax or legal advice.</strong> It does not hold money, connect to exchange accounts or place trades. Use it to learn and research, and make your own decisions.</p>}
      sections={[
        { id: 'volatility', title: 'Crypto assets are highly volatile', body: <p>Prices can move by tens of percent in a day and have historically fallen by more than 80–90% from their peaks. You can lose all of the money you invest. Markets trade 24 hours a day and can be hit by exchange failures, hacks, regulation and liquidity shocks.</p> },
        { id: 'forecasts', title: 'Forecasts are uncertain and often no better than naive guesses', body: <p>The model forecasts are statistical estimates. Their out-of-sample results are published on the Models page, including how they compare with simply predicting no price change. An 80% range means roughly one outcome in five is expected to fall outside it, and extreme moves can be far outside it.</p> },
        { id: 'signals', title: 'Research signals are not recommendations', body: <p>A research signal appears only when strict statistical checks pass. It is based on past data, assumed fees and slippage, and a simple long-or-cash rule without leverage. Past performance, including backtests, does not predict future results, and a signal does not consider your situation, goals or risk tolerance.</p> },
        { id: 'data', title: 'Data can be late, missing or wrong', body: <p>Data comes from third-party providers and can be delayed, revised or unavailable. Prices differ between exchanges and quote currencies (for example USDT and USD). Each value is shown with its source and age; check them before relying on a number.</p> },
        { id: 'no-advice', title: 'Seek independent advice', body: <p>If you are considering investing, speak with a qualified, regulated adviser and never invest money you cannot afford to lose.</p> },
      ]}
    />
  );
}
