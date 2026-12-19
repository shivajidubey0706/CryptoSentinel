'use client';

import { Empty, ErrorBox, Loading, Panel, StatusTag, Tag } from '@/components/dashboard/Panel';
import { useApi, type DataStatus, type NewsResponse } from '@/lib/api';
import { fmtDateTime, fmtSigned, toneClass } from '@/lib/format';

export function NewsPanel({ symbol, status }: { symbol: string; status: DataStatus | undefined }) {
  const news = useApi<NewsResponse>(`/research/${symbol}/news?limit=12`, { refreshInterval: 300000 });
  const articles = news.data?.symbol === symbol ? news.data.articles : null;
  return (
    <Panel title={`Latest ${symbol} headlines`} actions={status && <StatusTag status={status} />}
      sub="Real articles, newest first, each with its publisher and time (UTC). The score is computed from the headline only.">
      {news.error ? <ErrorBox error={news.error} onRetry={() => news.mutate()} /> : !articles ? <Loading height={220} /> : articles.length === 0 ? (
        <Empty title={`No headlines stored for ${symbol}`} description="They appear after the next successful news update." />
      ) : (
        <ul className="grid gap-x-8 lg:grid-cols-2">
          {articles.map(a => (
            <li key={a.published_at + a.title} className="grid grid-cols-[52px_minmax(0,1fr)] gap-3 border-b border-[color:var(--line)] py-2.5">
              <span className={`font-mono text-[13px] tnum ${toneClass(a.label === 'neutral' ? 0 : a.score)}`}>{fmtSigned(a.score, 2)}</span>
              <div className="min-w-0">
                <p className="break-words text-[13.5px] leading-5">
                  {a.url ? <a href={a.url} target="_blank" rel="noopener noreferrer" className="hover:underline">{a.title}</a> : a.title}
                </p>
                <p className="mt-1 flex flex-wrap items-center gap-x-2 text-[11.5px] text-[color:var(--ink-3)]">
                  <span>{a.domain}</span><span>{fmtDateTime(a.published_at)}</span>
                  <Tag tone={a.label === 'positive' ? 'live' : a.label === 'negative' ? 'down' : 'observed'}>{a.label}</Tag>
                </p>
              </div>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}
