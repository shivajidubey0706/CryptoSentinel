import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ForecastCard } from '@/components/predictions/ForecastCard';
import { rangeRecord } from '@/components/predictions/PredictionRange';
import type { HorizonPrediction } from '@/lib/market';

const metrics = { n: 365, mae: 0.01, rmse: 0.02, r2_oos_vs_zero: 0, direction_acc: null, up_share: 0.5 };

function horizon({ forecast = {}, interval = {}, h = 1 }: { forecast?: object; interval?: object; h?: number } = {}) {
  return {
    available: true, horizon: h,
    model: { version: 'pm-test', created_at: '2026-01-02T00:00:00Z', trained_through: '2025-12-31', test_range: ['2025-01-01', '2025-12-31'], validation_range: ['2022-01-01', '2024-12-31'] },
    forecast: {
      status: 'current', expected_feature_date: '2026-01-02', days_behind: 0, feature_date: '2026-01-02', target_date: '2026-01-03', created_at: '2026-01-03T00:20:00Z',
      reference_price: 100, predicted_return: 0, predicted_price: 100, lower_return: -0.05, upper_return: 0.04, lower_price: 95, upper_price: 104,
      p_up: 0.51, regressor: 'zero', classifier: 'base_rate', baseline_selected: true, classifier_is_baseline: true, constant_forecast: true, interval_note: '', reference_note: '', ...forecast,
    },
    evaluation: {
      selected_regressor: { validation: metrics, test: metrics }, no_change_baseline: { validation: metrics, test: metrics },
      best_ml: { name: 'ridge', validation: metrics, test: metrics }, direction: { validation: null, test: null },
      interval: { test_coverage: 0.99, live_test_coverage: 0.8, ...interval },
    },
    signal: { status: 'no_supported_signal', message: 'No buy/sell stance', checks: { significant_on_test: false }, round_trip_cost: 0.003, dm_test: null },
  } as unknown as HorizonPrediction;
}
const text = () => document.body.textContent!.replace(/\s+/g, ' ');

describe('ForecastCard', () => {
  it('leads with the range and explains a 0% forecast', () => {
    render(<ForecastCard h={horizon()} />);
    expect(screen.getByRole('region', { name: /80% range for/ }).textContent).toContain('$95.00 – $104.00');
    expect(text()).toMatch(/Forecast:\s*\+?0\.00%/);
    expect(text()).toContain('does not mean the price will stay still');
    expect(text()).toContain('Baseline estimate');
    expect(text()).not.toContain('Probability of a rise');
  });

  it('shows when the forecast was made, the data it used and its track record', () => {
    render(<ForecastCard h={horizon()} />);
    for (const t of ['Forecast made', 'Data used', 'Forecast for', 'Model trained', '292 of 365 days', 'on the other 73 days']) expect(text()).toContain(t);
  });

  it('says that 7-day results overlap', () => {
    render(<ForecastCard h={horizon({ h: 7 })} />);
    expect(text()).toContain('about 52 independent results');
  });

  it('never shows the coverage of a different range', () => {
    const h = horizon({ interval: { live_test_coverage: undefined } });
    expect(rangeRecord(h.evaluation)).toBeNull();
    render(<ForecastCard h={h} />);
    expect(text()).toContain('not measured for this model version');
    expect(text()).not.toContain('99');
  });

  it('labels an old forecast as stale', () => {
    render(<ForecastCard h={horizon({ forecast: { status: 'stale', days_behind: 3 } })} />);
    expect(text()).toContain('Stale forecast.');
    expect(text()).toContain('3 days behind');
  });

  it('says why there is no forecast', () => {
    render(<ForecastCard h={{ available: false, horizon: 1, reason: 'No trained model yet.' } as unknown as HorizonPrediction} />);
    expect(text()).toContain('No trained model yet.');
  });
});
