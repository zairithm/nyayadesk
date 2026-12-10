# NyayaDesk architecture

This document explains how the code is organised, how data moves through it, and where each requirement of the
problem statement is implemented and tested.

## Design principles

1. **The LLM narrates; it never decides.** Every number comes from deterministic, testable Python. The optional
   Gemini narrator only rephrases a finished verdict, and its text is discarded if it states a different probability.
2. **Evidence before argument.** No agent sees an item until the Evidence Locker has scored it. Quarantined items
   carry exactly zero weight.
3. **Every claim must quote its source.** The Forensic Skeptic strikes any claim whose quoted passage is not literally
   in an admitted item.
4. **Honest uncertainty.** Probabilities are shrunk toward 50% when evidence is thin and clamped to 25–75%.
5. **Engine and UI are separate.** `nyaya/` has no Streamlit import and is fully unit-tested; `ui/` only renders.

## Layers

```
app.py                 Composition root: sidebar settings → cached data → run_desk → one renderer per tab
│
├── ui/                Presentation (Streamlit only here)
│   ├── context.py     Context dataclass: everything a tab needs, built once per run
│   ├── views.py       Verdicts, Courtroom, Evidence Locker, Add item, Audit, How it works
│   ├── attack_lab.py  Attack Lab tab: fire tests, scorecard, before/after forecast chart
│   ├── components.py  Accessible building blocks (cards, charts with data tables, voice button)
│   ├── theme.py       WCAG-AA palette, Plotly defaults, stylesheet loader
│   └── styles/        base.css and high_contrast.css, coloured by CSS variables
│
└── nyaya/             Engine (pure Python, no UI)
    ├── models.py      Dataclasses (FeedItem, Claim, Verdict), enums, PriceStats TypedDict
    ├── market.py      Prices and news from yfinance, offline fallback, price statistics
    ├── guard.py       Evidence Locker: source trust, injection scan, hype, corroboration, price-tape check
    ├── court/         The courtroom, one module per agent
    │   ├── counsel.py Bull and Bear Counsel build claims from price and news
    │   ├── skeptic.py Forensic Skeptic sustains or strikes each claim
    │   ├── judge.py   Log-odds aggregation, calibration, verdict and "what would change my mind"
    │   └── quotes.py  Sentence splitting and verbatim-quote verification
    ├── portfolio.py   Risk desk: quarter-Kelly sizing under hard limits and a kill-switch
    ├── explain.py     English and Hindi explanations, optional Gemini narrator with number check
    ├── validation.py  Input validation and escaping for judge-typed items
    ├── attacks.py     Market Shock test items for the Attack Lab
    └── pipeline.py    run_desk: screen once, then hold one trial per ticker
```

Dependencies point one way only: `app.py → ui → nyaya`, and inside `nyaya`, `pipeline → court → guard/market → models`.

## Data flow for one run

```mermaid
sequenceDiagram
    participant App as app.py
    participant Mkt as market
    participant P as pipeline.run_desk
    participant G as guard.screen
    participant C as court.hold_trial
    participant R as portfolio.build_book
    App->>Mkt: load_prices / load_news_many (cached)
    App->>P: tickers, prices, news, judge + attack items
    P->>G: every item (deep-copied, never mutates the cache)
    G-->>P: items admitted or quarantined, with reasons
    loop each ticker
        P->>C: feed + price-tape evidence
        C->>C: counsel claims → skeptic rulings → judge
        C-->>P: Verdict
    end
    P-->>App: DeskResult(verdicts, feed)
    App->>R: verdicts + volatility + risk rules (Verdicts tab)
```

## Requirement traceability

| Requirement | Implementation | Tests |
|---|---|---|
| Multi-agent analysis with distinct roles | `nyaya/court/counsel.py`, `skeptic.py`, `judge.py` | `tests/test_court.py` |
| Probability forecast, not a bare buy/sell | `judge.judge` (log-odds, shrinkage, clamp, 80% range) | `test_probability_is_bounded_and_deterministic` |
| Every claim cites its evidence | `Claim.evidence_id` and `Claim.quote`, checked by `quotes.quote_in_source` | `test_every_claim_cites_a_real_passage`, `test_skeptic_strikes_misquote_and_missing_evidence` |
| "What would change my mind" | `judge._change_my_mind` (price levels, opposing drivers, quarantine counterfactual) | `test_change_my_mind_shows_counterfactual` |
| Resist fake news and manipulation | `guard.source_trust`, `hype_score`, `severe_terms` + corroboration, `price_contradiction` | `tests/test_guard.py` |
| Resist prompt injection (direct, hidden, encoded) | `guard.detect_injection`, `guard.normalise`, `guard.safe_excerpt` | `test_direct_injection_detected`, `test_hidden_injection_detected`, `test_encoded_blob_detected` |
| Quarantined evidence moves nothing | `FeedItem.weight` is 0 unless admitted; skeptic strikes claims on it | `test_quarantined_items_move_nothing` |
| Real macro shocks still move the right sectors | `counsel.macro_event` + `market.MACRO_SENSITIVITY` | `test_rate_hike_hits_realty_not_banks` |
| Market Shock round (Attack Lab) | `nyaya/attacks.py`, `ui/attack_lab.py` | `test_attack_lab_all_defended`, `test_fire_all_attacks_defends_everything` |
| Risk-managed portfolio | `portfolio.build_book` (per-stock, sector, gross caps, 2σ stops, kill-switch) | `tests/test_portfolio.py`, `test_kill_switch_from_sidebar` |
| Plain-language explanation for beginners, in Hindi too | `explain.explain_en`, `explain.explain_hi`, voice via `components.speak_button` | `test_explanations`, `test_high_contrast_and_hindi` |
| LLM cannot change the numbers | `explain.narrate` discards text with a different probability | `test_narrator_discarded_if_it_changes_number` |
| Live data with graceful failure | `market.load_prices` (retry, labelled simulated fallback), `load_news_many` (timeouts) | `test_load_prices_falls_back_when_offline`, `test_load_news_many_keeps_order_and_survives_failures` |
| Safe handling of user input | `validation.build_judge_item`, `safe_url`, `esc` | `tests/test_validation_explain.py`, `test_invalid_url_shows_error` |
| Reproducible, auditable output | Audit tab exports every claim, ruling and source as JSON | `test_app_renders_all_tabs` |
| Accessibility | WCAG-AA palette, high-contrast mode, chart data tables, keyboard-reachable controls | `test_high_contrast_and_hindi` |

## Key decisions

| Decision | Why |
|---|---|
| Deterministic engine, LLM only as narrator | A prompt injection has no number to hijack; results are testable and reproducible. |
| Counsels argue from rumours on purpose | The courtroom then *shows* what the guardrail stopped, instead of silently hiding it. |
| Probabilities clamped to 25–75% | Nobody can honestly forecast 5-day direction with more certainty; overconfidence is a bug. |
| Enums that hash like strings (`models.Choice`) | Type safety without breaking JSON export, pandas columns or dict lookups. |
| Offline simulated prices, clearly labelled | The demo never crashes when Yahoo is rate-limited, and it never passes off fake data as real. |
| Streamlit caching keyed on inputs | One desk run per (watchlist, extra items, horizon); repeated clicks cost nothing. |

## Extending the desk

- **New guard check:** add a function in `nyaya/guard.py`, call it from `_score_item`, and add a test in
  `tests/test_guard.py`.
- **New argument type:** add a `_..._claim` function in `nyaya/court/counsel.py` that returns a `Claim` quoting a real
  sentence; the skeptic and judge need no change.
- **New Attack Lab test:** add an entry to `ATTACKS` in `nyaya/attacks.py` with its expected `Admission`.
- **New tab:** write a `render_x(ctx: Context)` function in `ui/` and register it in `TABS` in `app.py`.
