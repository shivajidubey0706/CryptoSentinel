'use client';

import Link from 'next/link';
import { useState } from 'react';
import { Empty, ErrorBox, Loading, Panel } from '@/components/dashboard/Panel';
import { PageHeader, Reveal } from '@/components/market/bits';
import { useApi } from '@/lib/api';
import { fmtDate, fmtDateTime, fmtNum, fmtPct } from '@/lib/format';
import type { BacktestStats, ModelSummary, ModelsResponse, PerformanceResponse } from '@/lib/market';
import { BASELINES, MODEL_NAMES, PROVIDER_NAMES } from '@/lib/market';

const ratio = (a: number | null | undefined, b: number | null | undefined) => (a != null && b ? a / b - 1 : null);
const rel = (v: number | null) => (v == null ? '–' : `${v > 0 ? '+' : ''}${(v * 100).toFixed(1)}%`);

export function ModelsView() {
  const list = useApi<ModelsResponse>('/price-models');
  const [sel, setSel] = useState<{ symbol: string; horizon: number }>({ symbol: 'BTC', horizon: 1 });
  const models = list.data?.models ?? [];
  const n = models.length;
  const mlBeatsVal = models.filter(m => m.beats_zero_on_validation).length;
  const selectedNonBaseline = models.filter(m => !BASELINES.has(m.regressor));
  const testBetter = selectedNonBaseline.filter(m => (m.rmse.test[m.regressor] ?? 1) < (m.rmse.test.zero ?? 0)).length;
  const sigBetter = models.filter(m => m.dm_p_test != null && m.dm_p_test < 0.05 && (m.dm_stat_test ?? 0) < 0).length;
  const sigWorse = models.filter(m => m.dm_p_test != null && m.dm_p_test < 0.05 && (m.dm_stat_test ?? 0) > 0).length;
  const valGains = models.map(m => 1 - (m.rmse.validation[m.best_ml_regressor] ?? 1) / (m.rmse.validation.zero ?? 1));
  const bestGain = valGains.length ? Math.max(...valGains) : null;
  const clfWins = models.filter(m => !BASELINES.has(m.classifier)).length;

  return (
    <div className="space-y-5">
      <PageHeader kicker="Model performance" title="How well do the price models predict?"
        sub={<>Out-of-sample results for every coin and horizon, computed by walk-forward evaluation on real daily candles. The numbers below are produced by the last training run and are not edited by hand. <Link href="/help#methodology" className="text-[color:var(--accent-text)] hover:underline">Methodology →</Link></>} />

      {list.error ? <ErrorBox error={list.error} onRetry={() => list.mutate()} /> : !list.data ? <Loading height={420} /> : n === 0 ? (
        <Panel title="No trained models"><Empty title="Train the models first" description="Run: python scripts/pipeline.py train-price-models" /></Panel>
      ) : (
        <>
          <Reveal>
            <section className="panel p-4 sm:p-5">
              <h2 className="text-[16px] font-semibold">Summary of the latest run ({n} models)</h2>
              <ul className="mt-3 space-y-1.5 text-[14px] leading-6 text-[color:var(--ink-2)]">
                <li>• The best machine-learning model had lower validation error than “no change” in <strong>{mlBeatsVal} of {n}</strong> cases{bestGain != null && bestGain > 0 ? <>; the largest improvement was {fmtPct(bestGain, 2, false)} lower RMSE</> : null}.</li>
                <li>• A non-baseline model was selected in {selectedNonBaseline.length} cases; on the untouched test year it beat “no change” in <strong>{testBetter}</strong> of those.</li>
                <li>• Diebold–Mariano tests on the test year: best ML model significantly <strong>more</strong> accurate than no-change in {sigBetter} case(s), significantly <strong>less</strong> accurate in {sigWorse}.</li>
                <li>• A direction model beat the historical base rate on validation Brier score in <strong>{clfWins} of {n}</strong> cases; elsewhere the base rate is used for “probability of a rise”.</li>
              </ul>
              {sigBetter === 0 && (
                <p className="mt-3 text-[13px] leading-6 text-[color:var(--ink-3)]">
                  Conclusion from this run: daily price, volume and technical features did not provide a statistically reliable short-term forecasting edge for these coins over the test year. That is a common finding for liquid crypto markets; the platform shows it rather than hiding it.
                </p>
              )}
            </section>
          </Reveal>

          <section className="panel overflow-hidden">
            <div className="max-h-[520px] overflow-auto">
              <table className="coin-table">
                <thead>
                  <tr>
                    <th>Coin</th><th className="num">Horizon</th><th>Selected</th>
                    <th className="num">Best ML vs no-change (val.)</th><th className="num">Selected vs no-change (test)</th>
                    <th className="num hidden md:table-cell">Direction acc. (test)</th><th className="num hidden md:table-cell">Up days (test)</th>
                    <th className="num hidden lg:table-cell">80% coverage</th><th className="num hidden lg:table-cell">DM p (test)</th>
                  </tr>
                </thead>
                <tbody>
                  {models.map(m => (
                    <ModelRow key={`${m.symbol}-${m.horizon}`} m={m} active={sel.symbol === m.symbol && sel.horizon === m.horizon} onSelect={() => setSel({ symbol: m.symbol, horizon: m.horizon })} />
                  ))}
                </tbody>
              </table>
            </div>
            <p className="border-t border-[color:var(--line)] px-4 py-2.5 text-[11.5px] leading-5 text-[color:var(--ink-3)]">
              Relative RMSE: negative = lower error than always predicting 0%. Direction accuracy should be compared with the share of up days. DM p: Diebold–Mariano test of the best ML model against no-change (↑ = ML more accurate, ↓ = ML less accurate). Click a row for details.
            </p>
          </section>
          {list.data.skipped.length > 0 && (
            <p className="text-[12.5px] text-[color:var(--ink-3)]">Skipped: {list.data.skipped.map(s => `${s.symbol} ${s.horizon}d (${s.reason})`).join('; ')}.</p>
          )}
          <ModelDetail key={`${sel.symbol}-${sel.horizon}`} symbol={sel.symbol} horizon={sel.horizon} />
          <p className="text-[12.5px] text-[color:var(--ink-3)]">
            The separate sentiment study (does news sentiment predict BTC/ETH returns?) has its own evaluation on the <Link href="/methodology" className="underline">research methodology page</Link>.
          </p>
        </>
      )}
    </div>
  );
}

function ModelRow({ m, active, onSelect }: { m: ModelSummary; active: boolean; onSelect: () => void }) {
  const valRel = ratio(m.rmse.validation[m.best_ml_regressor], m.rmse.validation.zero);
  const testRel = ratio(m.rmse.test[m.regressor], m.rmse.test.zero);
  return (
    <tr onClick={onSelect} aria-selected={active} className={active ? '[&>td]:bg-[rgb(var(--accent-rgb)/0.07)]' : ''}>
      <td><button type="button" onClick={onSelect} className="font-semibold text-[color:var(--fg)] hover:underline">{m.symbol}</button></td>
      <td className="num">{m.horizon}d</td>
      <td className="text-[12.5px]">{MODEL_NAMES[m.regressor]}</td>
      <td className="num">{rel(valRel)}</td>
      <td className="num">{rel(testRel)}</td>
      <td className="num hidden md:table-cell">{fmtPct(m.direction_acc_test, 1, false)}</td>
      <td className="num hidden md:table-cell">{fmtPct(m.up_share_test, 1, false)}</td>
      <td className="num hidden lg:table-cell">{fmtPct(m.live_interval_coverage_test ?? m.interval_coverage_test, 0, false)}</td>
      <td className="num hidden lg:table-cell">{m.dm_p_test == null ? '–' : `${fmtNum(m.dm_p_test, 3)} ${(m.dm_stat_test ?? 0) < 0 ? '↑' : '↓'}`}</td>
    </tr>
  );
}

function BtRow({ label, s }: { label: string; s: BacktestStats }) {
  return (
    <tr><td>{label}</td><td className="num">{fmtPct(s.total_return, 1)}</td><td className="num">{fmtPct(s.ann_vol, 0, false)}</td>
      <td className="num">{s.sharpe == null ? '–' : fmtNum(s.sharpe, 2)}</td><td className="num">{fmtPct(s.max_drawdown, 1)}</td>
      <td className="num">{s.exposure != null ? fmtPct(s.exposure, 0, false) : '100%'}</td><td className="num">{s.trades ?? 1}</td></tr>
  );
}

function ModelDetail({ symbol, horizon }: { symbol: string; horizon: number }) {
  const perf = useApi<PerformanceResponse>(`/price-models/performance?symbol=${symbol}&horizon=${horizon}`);
  if (perf.error) return <ErrorBox error={perf.error} />;
  if (!perf.data) return <Loading height={360} />;
  const { metrics: m, metadata: meta } = perf.data;
  const bt = m.backtest;
  return (
    <div className="view-fade space-y-4">
      <Panel title={`${symbol} · ${horizon}-day model details`}
        sub={<>Version {perf.data.version}, trained {fmtDateTime(perf.data.created_at)}. {m.selection_rule}.</>}>
        <div className="grid gap-5 xl:grid-cols-2">
          <div className="overflow-x-auto">
            <table className="data-table">
              <caption className="mb-1 text-left text-[12px] font-semibold text-[color:var(--ink-2)]">Return models</caption>
              <thead><tr><th>Model</th><th className="num">RMSE val.</th><th className="num">RMSE test</th><th className="num">MAE test</th><th className="num">R² vs 0 (test)</th></tr></thead>
              <tbody>
                {Object.entries(m.regression).map(([k, v]) => (
                  <tr key={k} className={k === m.selected_regressor ? 'is-primary' : ''}>
                    <td>{MODEL_NAMES[k]}{k === m.selected_regressor ? ' ✓' : ''}</td>
                    <td className="num">{fmtNum(v.validation?.rmse, 4)}</td><td className="num">{fmtNum(v.test?.rmse, 4)}</td>
                    <td className="num">{fmtNum(v.test?.mae, 4)}</td><td className="num">{fmtNum(v.test?.r2_oos_vs_zero, 3)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="overflow-x-auto">
            <table className="data-table">
              <caption className="mb-1 text-left text-[12px] font-semibold text-[color:var(--ink-2)]">Direction models</caption>
              <thead><tr><th>Model</th><th className="num">Brier val.</th><th className="num">Brier test</th><th className="num">Acc. test</th><th className="num">AUC test</th></tr></thead>
              <tbody>
                {Object.entries(m.classification).map(([k, v]) => (
                  <tr key={k} className={k === m.selected_classifier ? 'is-primary' : ''}>
                    <td>{MODEL_NAMES[k]}{k === m.selected_classifier ? ' ✓' : ''}</td>
                    <td className="num">{fmtNum(v.validation?.brier, 4)}</td><td className="num">{fmtNum(v.test?.brier, 4)}</td>
                    <td className="num">{fmtPct(v.test?.accuracy, 1, false)}</td><td className="num">{v.test?.roc_auc == null ? '–' : fmtNum(v.test.roc_auc, 3)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
        {m.regimes.test && (
          <div className="mt-5 overflow-x-auto">
            <table className="data-table">
              <caption className="mb-1 text-left text-[12px] font-semibold text-[color:var(--ink-2)]">Test RMSE by volatility regime (high = 30-day volatility above its past median)</caption>
              <thead><tr><th>Regime</th><th className="num">Days</th>{Object.keys(m.regression).map(k => <th key={k} className="num">{MODEL_NAMES[k]}</th>)}</tr></thead>
              <tbody>
                {Object.entries(m.regimes.test).map(([reg, vals]) => (
                  <tr key={reg}><td>{reg === 'high_vol' ? 'High volatility' : 'Low volatility'}</td><td className="num">{vals.n}</td>
                    {Object.keys(m.regression).map(k => <td key={k} className="num">{fmtNum(vals[k], 4)}</td>)}</tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      {bt && (
        <Panel title="Research backtest (1-day horizon)" sub={<>{bt.rule}. Fees {bt.fee_bps_per_side} bps + slippage {bt.slippage_bps_per_side} bps per side, charged on every position change. Long-only, no leverage, no shorting. Uses {MODEL_NAMES[bt.model]}.</>}>
          <div className="grid gap-5 xl:grid-cols-2">
            {(['validation', 'test'] as const).map(seg => bt[seg] && (
              <div key={seg} className="overflow-x-auto">
                <table className="data-table">
                  <caption className="mb-1 text-left text-[12px] font-semibold text-[color:var(--ink-2)]">{seg === 'test' ? 'Test year' : 'Validation'}: {fmtDate(bt[seg]!.start)} – {fmtDate(bt[seg]!.end)}</caption>
                  <thead><tr><th>Strategy</th><th className="num">Return</th><th className="num">Vol</th><th className="num">Sharpe</th><th className="num">Max DD</th><th className="num">Exposure</th><th className="num">Trades</th></tr></thead>
                  <tbody>
                    <BtRow label="Model rule" s={bt[seg]!.strategy} />
                    <BtRow label="Buy and hold" s={bt[seg]!.buy_and_hold} />
                  </tbody>
                </table>
              </div>
            ))}
          </div>
          <p className="mt-3 text-[12px] leading-5 text-[color:var(--ink-3)]">Past backtest results do not predict future results. Real trading adds taxes, funding, outages and execution risk not modelled here.</p>
        </Panel>
      )}

      <Panel title="Training data and configuration">
        <dl className="grid gap-x-8 gap-y-3 text-[13px] sm:grid-cols-2">
          <div><dt className="text-[color:var(--ink-3)]">Target</dt><dd>{meta.target}</dd></div>
          <div><dt className="text-[color:var(--ink-3)]">Validation method</dt><dd>{meta.validation}</dd></div>
          <div><dt className="text-[color:var(--ink-3)]">Data</dt><dd>{Object.entries(meta.data_source).map(([k, v]) => `${PROVIDER_NAMES[k] ?? k} (${v} days)`).join(', ')} from {fmtDate(meta.history_start)}; final fit on {meta.n_train_final} rows to {fmtDate(meta.train_end_final_fit)}</dd></div>
          <div><dt className="text-[color:var(--ink-3)]">Periods</dt><dd>validation {fmtDate(meta.validation_range[0])} – {fmtDate(meta.validation_range[1])}; test {fmtDate(meta.test_range[0])} – {fmtDate(meta.test_range[1])}</dd></div>
          <div className="sm:col-span-2"><dt className="text-[color:var(--ink-3)]">Features ({meta.features.length})</dt><dd className="font-mono text-[12px] leading-6">{meta.features.join(', ')}</dd></div>
          <div className="sm:col-span-2"><dt className="text-[color:var(--ink-3)]">Parameters</dt><dd className="font-mono text-[12px] leading-6">{Object.entries(meta.params).map(([k, v]) => `${k}: ${v}`).join(' · ')}</dd></div>
        </dl>
      </Panel>
    </div>
  );
}
