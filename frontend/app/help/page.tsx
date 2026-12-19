import Link from 'next/link';
import { LegalPage } from '@/components/legal/LegalPage';
import { pageMetadata } from '@/lib/site';

export const metadata = pageMetadata({
  title: 'Help & methodology',
  description: 'Where the data comes from, how the price models are trained and evaluated, and how to read the numbers.',
  path: '/help',
});

export default function HelpPage() {
  return (
    <LegalPage
      title="Help & methodology"
      summary={<p className="!mt-0">This page explains the market platform: data sources, freshness labels, indicators, risk measures and the price models. The separate news-sentiment study has its own <Link href="/methodology" className="underline">research methodology page</Link>.</p>}
      sections={[
        { id: 'data', title: 'Where the data comes from', body: <>
          <p><strong>Daily candles</strong> (open, high, low, close, volume, trade count) come from the Binance public market-data API for each coin&apos;s USDT pair, back to the day the pair was listed. If Binance cannot be reached, Coinbase Exchange USD candles fill only the missing newer days. A candle is stored only after its UTC day (00:00–24:00 UTC) has closed.</p>
          <p><strong>Latest prices</strong> are the last trade on that exchange pair (24-hour rolling ticker), refreshed about once a minute while someone is using the site or the scheduler is on.</p>
          <p><strong>Market cap, supply and market-wide volume</strong> come from CoinGecko, which aggregates many exchanges. Its free API limits history to 365 days, so it is not used for long price history.</p>
          <p><strong>Volume is not “coins sold”.</strong> Exchange volume is the amount traded on one exchange pair; CoinGecko&apos;s volume is reported across exchanges. Trade count is the number of executed trades on the Binance pair.</p>
        </> },
        { id: 'freshness', title: 'Live, cached and stale', body: <>
          <ul>
            <li><strong>Live</strong>: fetched from the provider during this request.</li>
            <li><strong>Cached</strong>: a stored value younger than the staleness limit (15 minutes by default).</li>
            <li><strong>Stale</strong>: older than that, because the provider failed. It is shown with its age and a warning; nothing is estimated in its place.</li>
          </ul>
          <p>The <Link href="/status" className="underline">data status page</Link> lists every provider and scheduled job, with the last success and last failure.</p>
        </> },
        { id: 'indicators', title: 'Indicators and risk measures', body: <>
          <p>SMA and EMA are simple and exponential moving averages of daily closes. RSI(14) uses Wilder&apos;s smoothing. MACD is EMA(12) − EMA(26) with a 9-day signal line. Volatility is the standard deviation of daily log returns, annualised with 365 days. Drawdown is the fall from the highest close so far. Historical VaR 95% is the daily loss exceeded on 5% of days over the last year; CVaR is the average loss on those days. Stress scenarios replay the worst past 1-, 7- and 30-day moves on the latest close.</p>
          <p>All of these describe the past. Conventional readings such as “RSI above 70 is overbought” are not reliable predictions.</p>
        </> },
        { id: 'methodology', title: 'How the price models work', body: <>
          <p><strong>Target.</strong> For each coin and horizon h (1 and 7 days), the return from the close of UTC day t to the close of day t + h. The forecast is made at the close of t using only candles up to t.</p>
          <p><strong>Features.</strong> Recent log returns, 7/30/90-day momentum, realised and high-low (Parkinson) volatility, candle range and close position, gaps to EMA 12/26 and SMA 50/200, RSI, normalised MACD histogram, changes in exchange volume and trade count, taker-buy share, distance from the 1-year high and, for coins other than BTC, Bitcoin&apos;s return, momentum, volatility and trend. A unit test checks that changing any future candle leaves past features unchanged.</p>
          <p><strong>Models.</strong> Two baselines (predict no change; predict the historical mean), ridge regression and histogram gradient boosting for the return; a base-rate baseline, logistic regression and a gradient-boosting classifier for the direction.</p>
          <p><strong>Validation.</strong> Rows stay in time order. The last 365 labelled days are the <em>test</em> year. Before that, an expanding walk-forward refits every 30 days; each refit trains only on rows whose h-day outcome was already known (an h-day embargo), so overlapping labels never leak. Imputation and scaling are fitted inside each refit. “No change” is used unless another model is significantly more accurate on <em>validation</em> data; the test year is not used to choose a model.</p>
          <p><strong>80% range.</strong> It spans the 10th to 90th percentile of the model&apos;s last 365 out-of-sample errors, added to the forecast. Its track record repeats that calculation for every day of the test year, using only errors already known by then, and counts how often the actual close fell inside. It describes recent moves. It does not react to news or to a sudden change in volatility, and about 1 time in 5 the price is expected to end outside.</p>
          <p><strong>Deployment.</strong> After evaluation the selected models are refitted on all labelled data, saved as a versioned file and used for daily predictions. Predictions are stored when made and compared with the real outcome once the target day closes. Models are retrained on a schedule (weekly by default), never when a page loads.</p>
          <p><strong>Research signal.</strong> A “holding” or “cash” stance is shown only when the best model is significantly more accurate than no-change on both validation and test data (Diebold–Mariano, p &lt; 0.05), and a long-only backtest with fees and slippage beats both buy-and-hold and cash on the test year. Otherwise no stance is shown.</p>
        </> },
        { id: 'account', title: 'Accounts and privacy', body: <p>Browsing needs no account. An account stores your e-mail, a salted scrypt password hash, your watchlist and preferences. Sessions use an HttpOnly cookie, and you can delete your account at any time from the account page. See the <Link href="/privacy" className="underline">privacy notice</Link>.</p> },
      ]}
    />
  );
}
