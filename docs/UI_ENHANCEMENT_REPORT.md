# UI enhancement report: premium theme, ticker, scroll experience, Ask AI

Date: 25 Oct 2026. Architecture confirmed before changes: Next.js 16.4.3 (App Router, React 19, Tailwind 4, SWR, lightweight-charts) talking to FastAPI through the same-origin proxy `/api/backend/*`; SQLite. No new npm or pip packages were added.

## 1. Existing pieces reused

| Reused | How |
| --- | --- |
| `/api/v1/market/overview` and its SWR cache key | Feeds the new ticker, the hero preview, the freshness pill and the coin cards. One shared request, with no second provider integration. |
| `FreshnessBadge`, `FlashValue`, `CoinIcon`, `Reveal` (`components/market/bits.tsx`) | Ticker, hero and cards. `Reveal` gained `left` / `right` / `scale` variants. |
| `CoinField` (floating coins) | Now one depth layer of the new hero backdrop |
| `usePresence`, the motion CSS and reduced-motion rules from round 2 | Unchanged; extended |
| `/market/coins/{symbol}/history` and `/predictions/{symbol}` | Hero preview: real 90-day closes and the stored 7-day forecast |
| Ask AI (`components/assistant/AskAI.tsx`, `backend/app/routers/assistant.py`, `backend/app/services/assistant.py`) | Fixed and hardened, not replaced. Request/response contract unchanged. |
| Sign-in modal and guest access | Unchanged; the 40-check regression suite still passes |

## 2. Files changed

**Frontend:**

| File | Change |
| --- | --- |
| `app/globals.css` | Refined tokens: deeper navy, electric blue `#4f8dfd`, new `--cyan`, `--violet` and `--surface-2-rgb` in both themes. New premium layer: page backdrop, signal hairlines, glass header, panel depth, buttons, spotlight panels, hero backdrop, ticker, progress bar, chart entrance. Reduced-motion rules extended. |
| `components/layout/MarketTicker.tsx` | New |
| `components/layout/ScrollEffects.tsx` | New (scroll variables and progress bar) |
| `components/landing/HeroBackdrop.tsx` | New |
| `components/landing/HeroPreview.tsx` | New |
| `components/landing/Landing.tsx` | New hero layout, section separators, spotlight, reveal variants. All earlier content kept. |
| `components/layout/AppShell.tsx` | Page backdrop, ticker above the header, scroll effects |
| `components/market/bits.tsx` | `Reveal` variants |
| `components/ui/Button.tsx` | The primary variant uses the new button style |
| `components/assistant/AskAI.tsx` | Can be opened from the hero; one-time attention ring per session |
| `components/charts/CandleChart.tsx`, `TimeSeriesChart.tsx` | Entrance animation |
| `app/layout.tsx` | Theme colour |

**Backend:**

| File | Change |
| --- | --- |
| `app/services/assistant.py` | Live `.env` reload; current Anthropic request settings; refusal and truncation handling; OpenAI token parameter |
| `app/config.py` | `ai_effort`, `ai_env_file`; `AI_MAX_TOKENS` default raised to 16000 |
| `tests/test_assistant.py` | 3 new tests (15 in total) |
| `.env.example` | AI section updated |
| `.env` | **New. Didn't exist before; git-ignored.** Contains only empty AI placeholders. |

**Docs:** this file, `IMPLEMENTATION_REPORT.md`, `README.md`, `docs/API.md`, `docs/DEPLOYMENT.md`.

## 3. Background effects

**Page backdrop (all pages, static):**
- navy base;
- three very faint radial light fields: blue at the top left, violet at the top right, cyan at the bottom;
- a grid that fades out below the fold.

**Hero backdrop (home only):**

| Layer | Detail |
| --- | --- |
| Light fields | Three large soft blue, cyan and violet gradients drifting over 26–38 s (transform only) |
| Perspective grid | Cyan, tilted in 3D, fading upwards |
| Signal network | 12 nodes and 13 links. Nodes glow softly; 7 links carry a small travelling pulse. |
| Floating coins | The existing `CoinField`: ₿ and Ξ currency signs plus abstract coins, with varied sizes, opacities and speeds |
| Waveform | A smooth sum of sines that loops seamlessly. **It is decorative and deliberately not a price series**; it is marked `aria-hidden`. |

**Depth and parallax:**
- Three depth layers move by different amounts with scroll (`--hero-progress`).
- They also move slightly with the pointer (`--px`/`--py`), only on wide screens with a fine pointer, updated once per frame.

**Scroll calming:** the hero backdrop fades from opacity 1 to 0.15 over the first screen, so the data sections sit on the calm page backdrop.

**Performance:**
- CSS transforms and opacity only. No canvas and no animation loop in JS.
- The whole hero backdrop pauses when off-screen (IntersectionObserver) or when the tab is hidden.
- The network and some coins are hidden on small screens.
- Every layer is `pointer-events: none`, so the backdrop never blocks clicks or scrolling.
- `prefers-reduced-motion` stops all drift, parallax and pulses (browser-verified).

## 4. Top ticker

| Aspect | Behaviour |
| --- | --- |
| Position and size | First element on the page, 34 px tall on desktop and 32 px on phones. The navigation sits directly below it (verified: header top equals ticker bottom). It scrolls away normally; the header stays sticky. |
| Content | The first 8 tracked coins (BTC, ETH, BNB, XRP, SOL, TRX, DOGE, ADA): symbol, price, 24 h change with ▲/▼ and a sign. Each link has a full spoken label (e.g. "Bitcoin: $80,594, up 0.02% in 24 hours"), so direction never relies on colour alone. Each item links to its coin page. |
| Data source | The existing `/api/v1/market/overview` (Binance tickers via the backend cache). No new provider calls. The test compared every displayed price with the API at display precision: all 8 matched. |
| Freshness | A status chip on the left (links to `/status`), e.g. "Cached · Binance · 27s ago". "Live" only when every price was fetched during that request and is under 60 s old; "Stale" when the backend reports stale data; "Offline" when the backend stops answering after data was shown. The age keeps counting up between refreshes. |
| Motion | Two identical copies scrolled by `translateX(-50%)`, giving a seamless loop (copies measured identical to 0.1 px) at about 30 px/s. It pauses on hover, while any item has keyboard focus, or with the pause/play button (`aria-pressed`). The duplicate copy is `aria-hidden` and its links can't be tabbed to. |
| Phones | No auto-scroll; the strip swipes horizontally. |
| Reduced motion | Static and scrollable |
| Unavailable | Verified with the backend unreachable: "Prices unavailable — No prices are shown rather than old or estimated ones." **Zero price figures appear** in the ticker or the hero. |

## 5. Scroll experience and progress bar

**Scroll experience:**
- **Hero entrance:** staggered fade-up with a slight de-blur.
- **Reveals:** section headings, feature cards (alternating left, up and right; on screens under 1024 px they rise instead, so nothing widens the page) and results (scale). Each reveal triggers once via IntersectionObserver, never on every scroll movement.
- **Section transitions:** signal-line separators with a glowing node, and the calming hero backdrop.
- **Chart entrances:** candle and line charts mount only once their data has arrived, then wipe in from the left once. The animation fill mode is `backwards`, so no clipping remains for tooltips afterwards. The hero preview line draws itself in.
- **Hover:** cards lift with a cyan glow; feature and pipeline panels have a soft spotlight that follows the pointer; primary buttons lift and show a one-time sheen.
- **No scroll hijacking:** listeners are passive, no custom scrollbar is used, and keyboard scrolling is untouched.

**Progress bar:**
- A 2 px fixed bar at the top edge. It uses `transform: scaleX(...)`, so it never shifts the layout (verified: ticker top stays at 0).
- Driven by the same single passive, rAF-throttled listener, plus a ResizeObserver for content that loads later.
- Measured against real scroll: 0, 0.248, 0.661 and 1.000 for expected values of 0, 0.248, 0.662 and 1.0, and still exact after resizing the window.
- Hidden on pages too short to scroll.

## 6. Ask AI: root cause and fix

**Root cause:** there was no code fault. **`backend/.env` did not exist and no AI key was set anywhere** (checked by variable names only). The backend correctly answered "not configured". Two usability problems made this worse:

1. **`uvicorn --reload` only watches `.py` files.** A key added to `.env` was ignored until a manual restart, and the message didn't say which file to edit.
2. **The Anthropic request used out-of-date settings.** I checked them against Anthropic's current API reference:
   - the default model was not the current recommended one;
   - effort was not set explicitly;
   - `max_tokens` was 900. Thinking is always on with current Claude models and its tokens count towards `max_tokens`, so that cap could produce empty or cut-off answers.
   - Refusals (`stop_reason: "refusal"`) and truncation weren't reported.
   - For OpenAI's own API, newer models require `max_completion_tokens` instead of `max_tokens`.

**Fixes:**
- **Live reload:** `backend/.env` is re-read whenever it changes, and only for the AI variables. Pasting a key now works within seconds with no restart. The status message names the exact file path.
- **New `backend/.env`:** git-ignored, holding empty AI placeholders only. No existing file was overwritten.
- **Anthropic request updated:**
  - default model `claude-opus-5-5`;
  - `output_config.effort` from `AI_EFFORT` (default `medium`);
  - `AI_MAX_TOKENS` default 16000;
  - server-side refusal fallback (`fallbacks: "default"` with the `server-side-fallback-2026-07-01` beta header), skipped for Haiku models, which don't support it. Hidden thinking text is never forwarded to users.
- **Clear results for problem answers:** a refusal gives `ai_refused` ("declined… try rephrasing") and a cut-off answer gives `ai_truncated`. Both appear in the chat, the partial text is kept, and nothing is invented.
- **OpenAI:** `max_completion_tokens` on api.openai.com; `max_tokens` on other OpenAI-compatible services.
- **Already in place from round 2:**
  - Validation: the backend accepts questions up to 2,000 characters, at most 40 messages and the last 12 turns of history; the frontend blocks sending at 2,000 characters.
  - Rate limits: 6/min, 40/h and 150/day per IP.
  - Provider timeouts.
  - Error mapping: key rejected, model unavailable, quota, rate limit, provider down, timeout.
  - Duplicate submissions are prevented while a request is running.
  - Stop and Try again buttons, and safe formatting of answers.
  - Answers are grounded in verified site data (prices with timestamps and freshness, candles, indicators, risk, forecasts with model version and test metrics).
  - No personal data is sent, and keys never appear in logs or responses.

**Live verification on your running backend:**
1. With no key: `/assistant/status` reported not configured and named the file path.
2. I wrote an obviously **fake** key into `backend/.env`. One second later, **without a restart**, the status showed configured with `anthropic` / `claude-opus-5-5`.
3. A chat request then really reached `api.anthropic.com`, was rejected (HTTP 401), and came back to the user as "The AI provider rejected the server's API key" (`ai_auth`, 503).
4. The fake key was then blanked again.

This proves the reload, the network path and the error handling. **A real AI answer was not verified, because no valid key is available here.**

## 7. Environment variables (backend only, in `backend/.env`)

| Variable | Needed | Notes |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | One key is required | Default provider when set |
| `OPENAI_API_KEY` + `AI_MODEL` | Alternative | `AI_MODEL` must be a chat model your account can use |
| `AI_PROVIDER` | Only if both keys are set | `anthropic` or `openai` |
| `AI_MODEL` | Optional for Anthropic | Default `claude-opus-5-5`; `claude-sonnet-5-5` or `claude-haiku-5-5` cost less |
| `AI_EFFORT` | Optional | `low`, `medium` (default), `high`, `xhigh` or `max` (Anthropic) |
| `AI_MAX_TOKENS`, `AI_TIMEOUT_SECONDS` | Optional | 16000 and 60 |
| `OPENAI_BASE_URL` | Optional | For OpenAI-compatible services |

Never put keys in `frontend/.env*` or in any `NEXT_PUBLIC_*` variable.

## 8. Tests run (actual results)

| Check | Result |
| --- | --- |
| `npm run typecheck`, `npm run lint` | Clean |
| `npm run build` | Pass, 22 routes |
| Backend `pytest` | **86 passed** (15 Ask AI tests, including the new reload, refusal, truncation and request-field tests) |
| Market endpoints on the running backend | 200; ticker prices equal the API values |
| AI configuration (live, fake key) | Hot reload, real provider round trip, error mapping: verified as described in §6 |
| Round-3 interaction suite (`r3.mjs`, Chrome) | **26/26**: ticker position and height; 8 coins with real values; text direction labels; honest freshness label; continuous movement; seamless loop; hidden duplicate; hover pause and resume; pause button; Tab order (skip link → ticker → pause → logo → nav); pause on focus; focus ring; hero CTAs, pill and preview; hero opens Ask AI with the setup message; send disabled without a key; Escape closes; 0 console errors or duplicate-key warnings across 8 pages; reduced motion makes everything static; mobile ticker swipeable at 32 px; no mobile overflow; mobile Ask AI visible |
| Scroll test | Progress bar exact (see §5); hero fade from 1 to 0.15; reveals fire once (15/15 by page end) |
| Unavailable data (production server, backend unreachable) | Ticker and hero say unavailable; 0 price figures |
| Regression end-to-end suite from round 2 (`e2e.mjs`) | **40/40** (modal, guest, sign-up, session, CSRF, watchlist, Ask AI, charts, logout, mobile, reduced motion). The test account was deleted afterwards. |
| Overflow checks | Fixed two found during testing: the full-bleed hero used `100vw` (8 px desktop overflow, now subtracts the measured scrollbar width), and a sideways reveal widened phones by 2 px (now rises on narrow screens). Both re-measured at 0. |
| Light theme | Visually checked |

**Not run:** a real AI answer (no key); Safari and Firefox; a frame-rate measurement on low-end devices (only reasoned about from the techniques used); a screen-reader session.

## 9. Remaining limitations

- **Ask AI needs your key.** Paste it into `backend/.env`. The first real answer is the final verification.
- **"Live" is shown rarely.** Prices are cached for 60 s by design, so most visits show "Cached · Ns ago". That is the honest label.
- **The ticker shows 8 coins.** It would take a one-line change to `COUNT` to show more.
- **`text-gradient` relies on `background-clip: text`.** Very old browsers fall back to the plain accent colour.
- **The sentiment-study pages (`/research`, `/methodology`) only get the global theme**, not the new hero treatment.

## 10. Commands

```powershell
# Backend (from backend/)
.venv\Scripts\Activate.ps1          # or use your global Python, as you do now
uvicorn main:app --port 8000 --reload
python -m pytest -q tests

# Enable Ask AI: edit backend\.env, set ANTHROPIC_API_KEY=... and save (no restart needed)

# Frontend (from frontend/)
npm run dev                          # http://localhost:3000
npm run typecheck; npm run lint; npm run build; npm start
```


---

# Round 4 (25 Oct 2026): site-wide backdrop and status page

## Reusable site backdrop

One component, `components/layout/SiteBackdrop.tsx`, is mounted once in `AppShell`. It replaces the static `.app-bg` element; the CSS lives in the "Site-wide backdrop" block of `app/globals.css`.

| Layer | All pages |
| --- | --- |
| Base | Navy plus a faint grid that fades below the fold (from round 3) |
| Lights | Two large, soft blue and cyan fields drifting over 70–90 s |
| Motif | One decorative SVG per section. A radial mask keeps it at the screen edges, so tables and charts in the centre sit on plain navy. It moves up to 36 px with scroll (parallax) and fades in over 0.9 s when you move to another section. |

| Section (routes) | Motif |
| --- | --- |
| Home `/` | None. The richer hero backdrop from round 3 is used. |
| Markets, coin pages | Dotted abstract curves drifting slowly, plus faint vertical rules. Calmer intensity. |
| Predictions | Two soft "uncertainty-band" fans that breathe slowly, with a dashed centre line. No axes or values, and kept away from the real forecast chart in the middle. |
| Models | Network nodes pulsing at the edges, with pulses travelling along a few links |
| Research, methodology, help, risk | Rails with small data "packets" moving along them |
| Status | Telemetry traces with blinking blips and a slow scan band. Calmer intensity. |
| Sign-in, sign-up, password reset, watchlist, account, legal | Calm coin outlines (`CoinField`, light density) |
| Ask AI panel | Soft cyan and violet glows behind the conversation, and a slowly breathing gradient border. Both sit behind the messages, never over them. |

No motif contains numbers, axes, labels or anything that could be read as a price, forecast or metric. Every element is `aria-hidden` and `pointer-events: none`.

**Performance and accessibility (measured):**
- **Motion technique:** CSS transform, opacity and stroke-dash animations only. There's no JS frame loop, the geometry is computed once when the module loads, and the only state is a hidden-tab flag.
- **Hidden tab:** the `is-paused` class pauses every animation (checked: `running` → `paused` → `running`).
- **Reduced motion:** **0 animated elements on all 11 routes checked**. Motifs stay as static, faint shapes.
- **Never in the way:**
  - **No blocked clicks:** every link, button, input and table cell in view was hit-tested at its centre with `elementFromPoint`: **0 blocked** on 11 routes, at 1440 px and 390 px.
  - **No layout side effects:** no horizontal overflow, the header stays sticky, scrolling works.
  - **No errors:** 0 console errors.
- **Phones:** lower motif opacity, and the travelling extras are hidden.

## Status page

`components/market/DataStatusView.tsx` was rewritten on top of the extended `/api/v1/data-status`.

**Overview strip:**

| Tile | Labels shown |
| --- | --- |
| Providers | Healthy, Degraded, Unavailable or Partly checked |
| Cached prices | Fresh, Cached, Stale data or Unavailable, with the age of the prices and the snapshot |
| Daily candles | Up to date, or *N days behind*, plus the gap count |
| Job endpoints | Protected or Disabled |

**Sections:**
- **Providers table:** role, health with its reason, latest successful fetch (with latency), latest failed fetch with its safe error, the reachability check, and failures in a row.
- **Scheduler and jobs:** the real scheduler mode (*Not scheduled*, *Scheduled · in API* or *Scheduled · worker*), what that means, and how many scheduled runs have actually been recorded. Per job: latest run with its trigger, status, last success with row counts, and last failure. The browser "run job" buttons were removed, because the job token must never reach a browser; operator instructions replace them.
- **Price models:** a training tile (active models, trained-at, model files present) and an evaluation tile (models with stored metrics, how many chose a baseline, predictions stored).
- **Candle coverage per coin:** missing-day counts highlighted.

**Refresh:** measured at 2 requests in 65 s (every 30 s).

## Also fixed

The primary-button hover sheen escaped `<Button>` (used on the auth and account forms) and drew a large grey beam. `.btn-primary` now contains its own sheen.

## Tests (round 4)

| Check | Result |
| --- | --- |
| Typecheck, lint | Clean |
| Production build | Pass, 22 routes |
| Backdrop route checks, 1440 px | 11/11 routes pass (motif type, 0 blocked targets, no overflow, sticky header), 0 console errors |
| Same, 390 px | 11/11 |
| Same, reduced motion | 11/11 with 0 animations |
| Hidden-tab pause and section cross-fade | Verified |
| Round-3 suite (ticker, scroll, Ask AI) | 26/26 |
| Round-2 end-to-end suite (modal, auth, CSRF, watchlist, mobile) | 40/40. The test account was deleted afterwards (0 users left). |
