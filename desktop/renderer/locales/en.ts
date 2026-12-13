/**
 * English catalog (Plan 0069, ADR-0063).
 *
 * `en` is both the default locale and the test-suite locale, so each value here
 * is authored to equal the literal the corresponding renderer spec greps for —
 * a catalog typo surfaces as a failing existing spec rather than silent drift.
 *
 * Keys are dotted and namespaced by surface. Phase 2 covers all renderer chrome
 * (extracted via the `i18n/no-unkeyed-literals` guard); phases 5–6 add the
 * sidecar reason-codes, enum labels, and fixed-error entries. `{param}` and the
 * ICU-lite `{count, plural, …}` forms are resolved by `t()` (see `lib/i18n.ts`).
 * Numbers/dates/currency stay `en-US` (ADR-0063), so `#`/`{param}` numeric
 * values format `en-US` regardless of locale.
 */
import type { Catalog } from '../lib/i18n'

export const en = {
  // ── App shell: nav (App.tsx) ──
  'app.nav.primaryLabel': 'Primary',
  'app.nav.chart': 'Chart',
  'app.nav.alerts': 'Alerts',
  'app.nav.settings': 'Settings',

  // ── Alerts view (AlertsView.tsx) ──
  'alerts.alerts': 'Alerts',
  'alerts.watches': 'Watches',
  'alerts.alertHistory': 'Alert history',
  'alerts.disclaimer': 'Alerts report conditions the agent was asked to watch — facts, not advice.',
  'alerts.loadingWatches': 'Loading watches…',
  'alerts.watchesError': 'Failed to load watches:',
  'alerts.noWatches': 'No watches yet — ask the agent to create one.',
  'alerts.watchRowLabel': 'Watch {id}: {symbol} {timeframe} {kind} — {state}',
  'alerts.enabled': 'enabled',
  'alerts.disabled': 'disabled',
  'alerts.loadingHistory': 'Loading alert history…',
  'alerts.historyError': 'Failed to load alert history:',
  'alerts.nothingFired': 'Nothing has fired yet.',
  'alerts.watchFallback': 'watch {id}',
  'alerts.noConditionText': '(no condition text)',
  'alerts.kind.indicatorThreshold': 'indicator threshold',
  'alerts.kind.pattern': 'pattern',
  'alerts.createdAt': 'created {when} UTC',
  'alerts.deleteWatch': 'Delete watch {id}',
  'alerts.deleteConfirm': 'Delete watch {id} ({symbol} {timeframe}) and its alert history?',
  'alerts.editNote': 'Edit note for watch {id}',
  'alerts.noteInputLabel': 'Note for watch {id}',
  'alerts.saveNote': 'Save',
  'alerts.cancelNote': 'Cancel',

  // ── Toast (Toast.tsx) ──
  'toast.dismiss': 'Dismiss notification',

  // ── OHLCV chart view (OhlcvView.tsx) ──
  'ohlcv.viewLabel': 'OHLCV view for {symbol} {timeframe}',
  'ohlcv.refresh': 'Refresh',
  'ohlcv.refreshing': 'Refreshing…',
  'ohlcv.updated': 'Updated ✓',
  'ohlcv.backfillingLabel': 'Backfilling {symbol} {timeframe}',
  'ohlcv.backfilling': 'Backfilling…',
  'ohlcv.loadingChart': 'Loading chart',
  'ohlcv.loadingBars': 'Loading {symbol} {timeframe}…',
  'ohlcv.loadFailedPrefix': 'Failed to load',
  'ohlcv.retry': 'Retry',
  'ohlcv.emptyBars': 'No bars for {symbol} {timeframe} in this window.',
  'ohlcv.chartLabel': 'Candlestick chart for {symbol} {timeframe}, {count} bars',
  'ohlcv.loadingOlder': 'Loading older bars',
  'ohlcv.loadingHistory': 'Loading history…',
  'ohlcv.olderBarsError': 'Couldn’t load older bars:',
  'ohlcv.historyClampedNotice': 'showing max available history (~{days}d) for {timeframe}',
  'ohlcv.currentPriceLabel': 'Current price for {symbol}',

  // ── Symbol picker (SymbolPicker.tsx) ──
  'symbolPicker.symbol': 'Symbol',
  'symbolPicker.timeframe': 'Timeframe',
  'symbolPicker.symbolSuggestions': 'Symbol suggestions',
  'symbolPicker.deepUsdHint': 'deep USD',

  // ── Candlestick chart controls (CandlestickChart.tsx) ──
  'chart.selectingRange': 'Selecting range… (Esc to cancel)',
  'chart.selectRange': 'Select range',
  'chart.ariaLabel': 'Candlestick chart, {count} bars',
  // Drawing dock (DrawingRail.tsx, Plan 0097 / ADR-0091).
  'chart.draw.railLabel': 'Drawing tools',
  'chart.draw.select': 'Select / edit',
  'chart.draw.trendline': 'Trendline',
  'chart.draw.ray': 'Ray',
  'chart.draw.hline': 'Horizontal line',
  'chart.draw.vline': 'Vertical line',
  'chart.draw.rect': 'Rectangle / zone',
  'chart.draw.fib': 'Fibonacci retracement',
  // Trading-idea tools (Plan 0104 / ADR-0099).
  'chart.draw.long_position': 'Long position',
  'chart.draw.short_position': 'Short position',
  'chart.draw.date_range': 'Date range',
  'chart.draw.price_range': 'Price range',
  'chart.draw.date_price_range': 'Date & price range',
  'chart.draw.delete': 'Delete selected drawing',
  'chart.draw.hide': 'Hide agent drawing',
  // Drawing readouts (position R:R + range measures, Plan 0104).
  'chart.draw.readout.riskReward': 'R:R {rr}',
  'chart.draw.readout.target': 'T{n}',
  'chart.draw.readout.invalidation': 'Invalidation',
  'chart.draw.readout.liquidation': 'Liquidation',
  'chart.draw.readout.bars': '{n, plural, one {# bar} other {# bars}}',
  'chart.draw.readout.days': '{n, plural, one {# day} other {# days}}',
  'chart.draw.readout.hours': '{n, plural, one {# hour} other {# hours}}',
  'chart.draw.readout.priceDelta': 'Δ {value} ({pct}%)',
  // Agent advisory position (Plan 0104 phase 4, ADR-0029/0099).
  'chart.draw.advisory': 'Advisory',
  'chart.draw.advisoryTooltip': 'Advisory — {rationale}',
  // Market-structure badge (MarketStructureBadge.tsx, Plan 0092 / ADR-0084).
  'chart.structure.label': 'Structure',
  'chart.structure.trend.up': 'Up',
  'chart.structure.trend.down': 'Down',
  'chart.structure.trend.range': 'Range',

  // ── Enum labels (closed condition/signal vocabularies + passthrough enums) ──
  // Every enum value the sidecar ships as a raw token is a *closed* set, so the
  // renderer translates it through this catalog (Plan 0069 phase 5, ADR-0063).
  // Candlestick pattern names (analysis patterns._DETECTORS).
  'enum.pattern.doji': 'doji',
  'enum.pattern.hammer': 'hammer',
  'enum.pattern.hanging_man': 'hanging man',
  'enum.pattern.marubozu': 'marubozu',
  'enum.pattern.bullish_engulfing': 'bullish engulfing',
  'enum.pattern.bearish_engulfing': 'bearish engulfing',
  'enum.pattern.dark_cloud_cover': 'dark cloud cover',
  'enum.pattern.piercing_line': 'piercing line',
  'enum.pattern.bullish_harami': 'bullish harami',
  'enum.pattern.bearish_harami': 'bearish harami',
  'enum.pattern.morning_star': 'morning star',
  'enum.pattern.evening_star': 'evening star',
  'enum.pattern.three_white_soldiers': 'three white soldiers',
  'enum.pattern.three_black_crows': 'three black crows',

  // ── Fixed sidecar error details (client.ts localizeErrorDetail) ──
  // Only the FIXED HTTP `detail=` constants are mapped; dynamic `str(exc)`
  // passthrough renders its upstream English text unchanged (ADR-0063 seam).
  'error.detail.noSecretsStore': 'secrets store not configured',
  'error.detail.noMcpSecretPath': 'mcp secret path not configured',
  'error.detail.noAlertingPersistence': 'alerting persistence not configured',

  // ── Settings view (SettingsView.tsx) ──
  'settings.appearance.heading': 'Appearance',
  'settings.appearance.lede.pre': 'Choose how the app looks. ',
  'settings.appearance.lede.system': 'System',
  'settings.appearance.lede.post':
    " follows your operating system's light/dark setting; Light and Dark pin it regardless of the OS.",
  'settings.appearance.theme.label': 'Theme',
  'settings.appearance.theme.light': 'Light',
  'settings.appearance.theme.dark': 'Dark',
  'settings.appearance.theme.system': 'System',
  'settings.appearance.language.label': 'Language',
  'settings.chartStyle.heading': 'Chart style',
  'settings.chartStyle.lede.pre':
    'Recolour and resize the candlestick chart’s lines and markers. Colours and widths are saved ',
  'settings.chartStyle.lede.perTheme': 'per theme',
  'settings.chartStyle.lede.post': "; you're editing the theme the chart is currently showing.",
  'settings.mcp.heading': 'MCP access',
  'settings.mcp.lede':
    'Claude Desktop and other MCP clients connect to the sidecar at the URL below using the bearer token. The token is long-lived and survives app restarts.',
  'settings.mcp.endpointUrl.label': 'Endpoint URL',
  'settings.mcp.bearerToken.label': 'Bearer token',
  'settings.mcp.loading': 'Loading…',
  'settings.mcp.hide': 'Hide',
  'settings.mcp.reveal': 'Reveal',
  'settings.mcp.copied': 'Copied!',
  'settings.mcp.copy': 'Copy',
  'settings.mcp.rotating': 'Rotating…',
  'settings.mcp.rotate': 'Rotate',
  'settings.mcp.rotateWarning':
    'Rotating generates a new token and invalidates the existing one immediately. Any active MCP clients will need to be reconfigured with the new token.',
  'settings.mcp.lifecycle.label': 'Sidecar lifecycle',
  'settings.mcp.lifecycle.lede':
    'The sidecar runs as a standalone process — closing this window does not stop it. MCP clients can keep talking to it. Click below to stop it explicitly.',
  'settings.mcp.stopping': 'Stopping…',
  'settings.mcp.stopRequested': 'Stop requested',
  'settings.mcp.stopSidecar': 'Stop sidecar',
  'settings.mcp.shutdownRequested':
    'Sidecar shutdown requested. The viewer will lose its sidecar connection.',
  'settings.mcp.snippet.label': 'Claude Desktop snippet',
  'settings.mcp.snippet.pre': 'Paste this into ',
  'settings.mcp.configFilename': 'claude_desktop_config.json',
  'settings.mcp.snippet.post': '. Reveal the token first so the snippet contains the real value.',

  // ── Theme toggle (ThemeToggle.tsx) ──
  'themeToggle.system': 'System',
  'themeToggle.light': 'Light',
  'themeToggle.dark': 'Dark',
  'themeToggle.ariaLabel': 'Theme: {current}. Activate to switch to {next}.',
  'themeToggle.title': 'Theme: {current}',

  // ── Chart-style controls (ChartStyleControls.tsx) ──
  'chartStyle.candleTypeLabel': 'Candle type',
  'chartStyle.lineAreaNotePre': 'Line and Area draw a single colour (the ',
  'chartStyle.candleUp': 'Candle up',
  'chartStyle.lineAreaNotePost': ' colour). Switch to Candles or OHLC bars to change it.',
  'chartStyle.editingPre': 'Editing ',
  'chartStyle.editingPost': ' theme — switch theme in Appearance to edit the other set.',
  'chartStyle.widthLabel': 'Width',
  'chartStyle.colorLabel': 'Color',
  'chartStyle.resetButton': 'Reset chart style',

  // ── Chart legend (ChartLegend.tsx) — Plan 0096 phase 2/3 ──
  'chartLegend.ariaLabel': 'Chart layers legend',
  'chartLegend.settingsAria': 'Style {layerName}',
  'chartLegend.presetLabel': 'Preset',
  'chartLegend.presetCustom': 'Custom',
  'chartLegend.savePreset': 'Save as…',
  'chartLegend.saveConfirm': 'Save',
  'chartLegend.presetNamePlaceholder': 'Preset name',
  'chartLegend.collapseAria': 'Collapse indicator panel',
  'chartLegend.expandAria': 'Show indicator panel',
  'chartLegend.hideAll': 'Hide all indicators',
  'chartLegend.showAll': 'Show indicators',
  'chartLegend.preset.clean': 'Clean',
  'chartLegend.preset.trend': 'Trend',
  'chartLegend.preset.meanReversion': 'Mean-reversion',
  'chartLegend.preset.patterns': 'Patterns',

  // ── Chart side dock (ChartSidePanel.tsx) — Plan 0096 phase 4 ──
  'sidePanel.expandAria': 'Show symbol details',
  'sidePanel.collapseAria': 'Hide symbol details',
  'sidePanel.title': 'Details',
  'sidePanel.last': 'Last',
  'sidePanel.change': 'Change',
  'sidePanel.open': 'Open',
  'sidePanel.high': 'High',
  'sidePanel.low': 'Low',
  'sidePanel.close': 'Close',
  'sidePanel.volume': 'Volume',
  'sidePanel.asOf': 'As of',
  'sidePanel.noData': 'No data',

  // ── Layers panel (LayersPanel.tsx) ──
  'layers.panelAriaLabel': 'Chart layers',
  'layers.heading': 'Layers',
  'layers.toggleAria': 'Toggle {layerName}',
  'layers.resizeAria': 'Resize the layers panel',
  'layers.addIndicator': '+ Indicator',
  'layers.kindLabel': 'Indicator',
  'layers.periodLabel': 'Period',
  'layers.stdDevLabel': 'Std dev (k)',
  'layers.addButton': 'Add',
  'layers.removeAria': 'Remove {layerName}',
  'layers.invalidPeriod': 'Period must be a whole number greater than 0.',
  'layers.invalidStdDev': 'Std dev must be greater than 0.',
  'layers.kind.ema': 'EMA',
  'layers.kind.sma': 'SMA',
  'layers.kind.bbands': 'Bollinger Bands',
  'layers.kind.supertrend': 'Supertrend',
  'layers.kind.ichimoku': 'Ichimoku',
  'layers.kind.stochastic': 'Stochastic',
  'layers.kind.stoch_rsi': 'Stochastic RSI',
  'layers.kind.cci': 'CCI',
  'layers.kind.williams_r': 'Williams %R',
  'layers.kind.roc': 'Rate of Change',
  'layers.kind.mfi': 'Money Flow Index',
  'layers.kind.cmf': 'Chaikin Money Flow',
  'layers.kind.ad_line': 'A/D Line',
  'layers.kind.rsi': 'RSI',
  'layers.kind.macd': 'MACD',
  'layers.kind.fibonacci': 'Fibonacci',
  'layers.kind.pivot_points': 'Pivot points',
  'layers.kind.anchored_vwap': 'Anchored VWAP',

  // ── Glossary tooltip chrome (GlossaryTerm.tsx) — prose is phase 3 ──
  'glossary.howComputedLabel': "How it's computed",
  'glossary.whatItMeansLabel': 'What it means',
} satisfies Catalog
