/**
 * Russian catalog (Plan 0069 phase 6, ADR-0063).
 *
 * Mirrors every key in `en` — enforced two ways: `satisfies Record<keyof typeof
 * en, string>` fails the typecheck on a missing or extra key, and
 * `locales/parity.test.ts` re-checks the key sets at runtime (both directions).
 *
 * Placeholders (`{param}`) and the ICU-lite `{count, plural, …}` forms are
 * preserved verbatim — only the surrounding words change. Russian needs three
 * count categories, so plural arms carry `one`/`few`/`many`/`other` (English
 * had only `one`/`other`); `Intl.PluralRules('ru')` in `t()` selects the arm.
 * Numbers/dates/currency stay `en-US` by decision (ADR-0063), so `#` and numeric
 * `{param}` values still format `en-US` here.
 *
 * Accepted English residue (NOT translated — the documented ADR-0063 seam):
 * external news headlines, symbol names, dynamic `str(exc)` data-layer errors,
 * the forecast `fallback_reason` composed diagnostic, and raw upstream
 * classification text. Everything closed-vocabulary IS translated (below).
 */
import type { Catalog } from '../lib/i18n'
import type { en } from './en'

export const ru = {
  // ── App shell: nav (App.tsx) ──
  'app.nav.primaryLabel': 'Основные',
  'app.nav.chart': 'График',
  'app.nav.alerts': 'Оповещения',
  'app.nav.settings': 'Настройки',

  // ── Alerts view (AlertsView.tsx) ──
  'alerts.alerts': 'Оповещения',
  'alerts.watches': 'Наблюдения',
  'alerts.alertHistory': 'История оповещений',
  'alerts.disclaimer':
    'Оповещения сообщают об условиях, за которыми агент следит по запросу, — это факты, а не советы.',
  'alerts.loadingWatches': 'Загрузка наблюдений…',
  'alerts.watchesError': 'Не удалось загрузить наблюдения:',
  'alerts.noWatches': 'Пока нет наблюдений — попросите агента создать одно.',
  'alerts.watchRowLabel': 'Наблюдение {id}: {symbol} {timeframe} {kind} — {state}',
  'alerts.enabled': 'включено',
  'alerts.disabled': 'выключено',
  'alerts.loadingHistory': 'Загрузка истории оповещений…',
  'alerts.historyError': 'Не удалось загрузить историю оповещений:',
  'alerts.nothingFired': 'Пока ничего не сработало.',
  'alerts.watchFallback': 'наблюдение {id}',
  'alerts.noConditionText': '(нет текста условия)',
  'alerts.kind.indicatorThreshold': 'порог индикатора',
  'alerts.kind.pattern': 'паттерн',
  'alerts.createdAt': 'создано {when} UTC',
  'alerts.deleteWatch': 'Удалить наблюдение {id}',
  'alerts.deleteConfirm':
    'Удалить наблюдение {id} ({symbol} {timeframe}) и его историю оповещений?',
  'alerts.editNote': 'Изменить заметку наблюдения {id}',
  'alerts.noteInputLabel': 'Заметка наблюдения {id}',
  'alerts.saveNote': 'Сохранить',
  'alerts.cancelNote': 'Отмена',

  // ── Toast (Toast.tsx) ──
  'toast.dismiss': 'Закрыть уведомление',

  // ── OHLCV chart view (OhlcvView.tsx) ──
  'ohlcv.viewLabel': 'Представление OHLCV для {symbol} {timeframe}',
  'ohlcv.refresh': 'Обновить',
  'ohlcv.refreshing': 'Обновление…',
  'ohlcv.updated': 'Обновлено ✓',
  'ohlcv.backfillingLabel': 'Догрузка {symbol} {timeframe}',
  'ohlcv.backfilling': 'Догрузка…',
  'ohlcv.loadingChart': 'Загрузка графика',
  'ohlcv.loadingBars': 'Загрузка {symbol} {timeframe}…',
  'ohlcv.loadFailedPrefix': 'Не удалось загрузить',
  'ohlcv.retry': 'Повторить',
  'ohlcv.emptyBars': 'Нет баров для {symbol} {timeframe} в этом окне.',
  'ohlcv.chartLabel': 'Свечной график для {symbol} {timeframe}, {count} баров',
  'ohlcv.loadingOlder': 'Загрузка более ранних баров',
  'ohlcv.loadingHistory': 'Загрузка истории…',
  'ohlcv.olderBarsError': 'Не удалось загрузить более ранние бары:',
  'ohlcv.historyClampedNotice':
    'показана максимально доступная история (~{days} дн.) для {timeframe}',
  'ohlcv.currentPriceLabel': 'Текущая цена для {symbol}',

  // ── Symbol picker (SymbolPicker.tsx) ──
  'symbolPicker.symbol': 'Символ',
  'symbolPicker.timeframe': 'Таймфрейм',
  'symbolPicker.symbolSuggestions': 'Подсказки символов',
  'symbolPicker.deepUsdHint': 'глубокий USD',

  // ── Candlestick chart controls (CandlestickChart.tsx) ──
  'chart.selectingRange': 'Выбор диапазона… (Esc для отмены)',
  'chart.selectRange': 'Выбрать диапазон',
  'chart.ariaLabel': 'Свечной график, {count} баров',
  // Drawing dock (DrawingRail.tsx, Plan 0097 / ADR-0091).
  'chart.draw.railLabel': 'Инструменты рисования',
  'chart.draw.select': 'Выбрать / изменить',
  'chart.draw.trendline': 'Линия тренда',
  'chart.draw.ray': 'Луч',
  'chart.draw.hline': 'Горизонтальная линия',
  'chart.draw.vline': 'Вертикальная линия',
  'chart.draw.rect': 'Прямоугольник / зона',
  'chart.draw.fib': 'Коррекция Фибоначчи',
  // Trading-idea tools (Plan 0104 / ADR-0099).
  'chart.draw.long_position': 'Длинная позиция',
  'chart.draw.short_position': 'Короткая позиция',
  'chart.draw.date_range': 'Диапазон дат',
  'chart.draw.price_range': 'Диапазон цен',
  'chart.draw.date_price_range': 'Диапазон дат и цен',
  'chart.draw.delete': 'Удалить выбранный рисунок',
  'chart.draw.hide': 'Скрыть рисунок агента',
  // Drawing readouts (position R:R + range measures, Plan 0104).
  'chart.draw.readout.riskReward': 'Р/П {rr}',
  'chart.draw.readout.target': 'Ц{n}',
  'chart.draw.readout.invalidation': 'Инвалидация',
  'chart.draw.readout.liquidation': 'Ликвидация',
  'chart.draw.readout.bars': '{n, plural, one {# бар} few {# бара} many {# баров} other {# бара}}',
  'chart.draw.readout.days': '{n, plural, one {# день} few {# дня} many {# дней} other {# дня}}',
  'chart.draw.readout.hours': '{n, plural, one {# час} few {# часа} many {# часов} other {# часа}}',
  'chart.draw.readout.priceDelta': 'Δ {value} ({pct}%)',
  // Agent advisory position (Plan 0104 phase 4, ADR-0029/0099).
  'chart.draw.advisory': 'Рекомендация',
  'chart.draw.advisoryTooltip': 'Рекомендация — {rationale}',
  // Market-structure badge (MarketStructureBadge.tsx, Plan 0092 / ADR-0084).
  'chart.structure.label': 'Структура',
  'chart.structure.trend.up': 'Вверх',
  'chart.structure.trend.down': 'Вниз',
  'chart.structure.trend.range': 'Диапазон',

  // ── Enum labels (closed condition/signal vocabularies + passthrough enums) ──
  // Candlestick pattern names.
  'enum.pattern.doji': 'дожи',
  'enum.pattern.hammer': 'молот',
  'enum.pattern.hanging_man': 'повешенный',
  'enum.pattern.marubozu': 'марубозу',
  'enum.pattern.bullish_engulfing': 'бычье поглощение',
  'enum.pattern.bearish_engulfing': 'медвежье поглощение',
  'enum.pattern.dark_cloud_cover': 'завеса из тёмных облаков',
  'enum.pattern.piercing_line': 'просвет в облаках',
  'enum.pattern.bullish_harami': 'бычья харами',
  'enum.pattern.bearish_harami': 'медвежья харами',
  'enum.pattern.morning_star': 'утренняя звезда',
  'enum.pattern.evening_star': 'вечерняя звезда',
  'enum.pattern.three_white_soldiers': 'три белых солдата',
  'enum.pattern.three_black_crows': 'три чёрные вороны',

  // ── Fixed sidecar error details (client.ts localizeErrorDetail) ──
  'error.detail.noSecretsStore': 'хранилище секретов не настроено',
  'error.detail.noMcpSecretPath': 'путь к секрету MCP не настроен',
  'error.detail.noAlertingPersistence': 'хранилище оповещений не настроено',

  // ── Settings view (SettingsView.tsx) ──
  'settings.appearance.heading': 'Внешний вид',
  'settings.appearance.lede.pre': 'Выберите, как выглядит приложение. ',
  'settings.appearance.lede.system': 'Система',
  'settings.appearance.lede.post':
    ' следует настройке светлой/тёмной темы вашей операционной системы; «Светлая» и «Тёмная» фиксируют её независимо от ОС.',
  'settings.appearance.theme.label': 'Тема',
  'settings.appearance.theme.light': 'Светлая',
  'settings.appearance.theme.dark': 'Тёмная',
  'settings.appearance.theme.system': 'Система',
  'settings.appearance.language.label': 'Язык',
  'settings.chartStyle.heading': 'Стиль графика',
  'settings.chartStyle.lede.pre':
    'Измените цвета и толщину линий и маркеров свечного графика. Цвета и толщина сохраняются ',
  'settings.chartStyle.lede.perTheme': 'для каждой темы',
  'settings.chartStyle.lede.post': '; вы редактируете тему, которую график показывает сейчас.',
  'settings.mcp.heading': 'Доступ MCP',
  'settings.mcp.lede':
    'Claude Desktop и другие MCP-клиенты подключаются к сайдкару по адресу ниже с помощью bearer-токена. Токен долгоживущий и сохраняется между перезапусками приложения.',
  'settings.mcp.endpointUrl.label': 'URL конечной точки',
  'settings.mcp.bearerToken.label': 'Bearer-токен',
  'settings.mcp.loading': 'Загрузка…',
  'settings.mcp.hide': 'Скрыть',
  'settings.mcp.reveal': 'Показать',
  'settings.mcp.copied': 'Скопировано!',
  'settings.mcp.copy': 'Копировать',
  'settings.mcp.rotating': 'Ротация…',
  'settings.mcp.rotate': 'Сменить',
  'settings.mcp.rotateWarning':
    'Ротация создаёт новый токен и немедленно аннулирует существующий. Все активные MCP-клиенты придётся перенастроить на новый токен.',
  'settings.mcp.lifecycle.label': 'Жизненный цикл сайдкара',
  'settings.mcp.lifecycle.lede':
    'Сайдкар работает как отдельный процесс — закрытие этого окна его не останавливает. MCP-клиенты могут продолжать с ним общаться. Нажмите ниже, чтобы остановить его явно.',
  'settings.mcp.stopping': 'Остановка…',
  'settings.mcp.stopRequested': 'Запрошена остановка',
  'settings.mcp.stopSidecar': 'Остановить сайдкар',
  'settings.mcp.shutdownRequested':
    'Запрошено выключение сайдкара. Просмотрщик потеряет соединение с сайдкаром.',
  'settings.mcp.snippet.label': 'Сниппет для Claude Desktop',
  'settings.mcp.snippet.pre': 'Вставьте это в ',
  'settings.mcp.configFilename': 'claude_desktop_config.json',
  'settings.mcp.snippet.post':
    '. Сначала покажите токен, чтобы сниппет содержал реальное значение.',

  // ── Theme toggle (ThemeToggle.tsx) ──
  'themeToggle.system': 'Система',
  'themeToggle.light': 'Светлая',
  'themeToggle.dark': 'Тёмная',
  'themeToggle.ariaLabel': 'Тема: {current}. Активируйте, чтобы переключить на {next}.',
  'themeToggle.title': 'Тема: {current}',

  // ── Chart-style controls (ChartStyleControls.tsx) ──
  'chartStyle.candleTypeLabel': 'Тип свечей',
  'chartStyle.lineAreaNotePre': 'Линия и Область рисуются одним цветом (цвет ',
  'chartStyle.candleUp': 'Свеча вверх',
  'chartStyle.lineAreaNotePost': '). Переключитесь на Свечи или OHLC-бары, чтобы изменить его.',
  'chartStyle.editingPre': 'Редактируется ',
  'chartStyle.editingPost':
    ' тема — смените тему во «Внешнем виде», чтобы редактировать другой набор.',
  'chartStyle.widthLabel': 'Толщина',
  'chartStyle.colorLabel': 'Цвет',
  'chartStyle.resetButton': 'Сбросить стиль графика',

  // ── Chart legend (ChartLegend.tsx) — Plan 0096 phase 2/3 ──
  'chartLegend.ariaLabel': 'Легенда слоёв графика',
  'chartLegend.settingsAria': 'Стиль {layerName}',
  'chartLegend.presetLabel': 'Пресет',
  'chartLegend.presetCustom': 'Свой',
  'chartLegend.savePreset': 'Сохранить как…',
  'chartLegend.saveConfirm': 'Сохранить',
  'chartLegend.presetNamePlaceholder': 'Название пресета',
  'chartLegend.collapseAria': 'Свернуть панель индикаторов',
  'chartLegend.expandAria': 'Показать панель индикаторов',
  'chartLegend.hideAll': 'Скрыть все индикаторы',
  'chartLegend.showAll': 'Показать индикаторы',
  'chartLegend.preset.clean': 'Чистый',
  'chartLegend.preset.trend': 'Тренд',
  'chartLegend.preset.meanReversion': 'Возврат к среднему',
  'chartLegend.preset.patterns': 'Паттерны',

  // ── Chart side dock (ChartSidePanel.tsx) — Plan 0096 phase 4 ──
  'sidePanel.expandAria': 'Показать сведения о символе',
  'sidePanel.collapseAria': 'Скрыть сведения о символе',
  'sidePanel.title': 'Сведения',
  'sidePanel.last': 'Последняя',
  'sidePanel.change': 'Изменение',
  'sidePanel.open': 'Открытие',
  'sidePanel.high': 'Максимум',
  'sidePanel.low': 'Минимум',
  'sidePanel.close': 'Закрытие',
  'sidePanel.volume': 'Объём',
  'sidePanel.asOf': 'На',
  'sidePanel.noData': 'Нет данных',

  // ── Layers panel (LayersPanel.tsx) ──
  'layers.panelAriaLabel': 'Слои графика',
  'layers.heading': 'Слои',
  'layers.toggleAria': 'Переключить {layerName}',
  'layers.resizeAria': 'Изменить ширину панели слоёв',
  'layers.addIndicator': '+ Индикатор',
  'layers.kindLabel': 'Индикатор',
  'layers.periodLabel': 'Период',
  'layers.stdDevLabel': 'Ст. откл. (k)',
  'layers.addButton': 'Добавить',
  'layers.removeAria': 'Удалить {layerName}',
  'layers.invalidPeriod': 'Период должен быть целым числом больше 0.',
  'layers.invalidStdDev': 'Стандартное отклонение должно быть больше 0.',
  'layers.kind.ema': 'EMA',
  'layers.kind.sma': 'SMA',
  'layers.kind.bbands': 'Полосы Боллинджера',
  'layers.kind.supertrend': 'Supertrend',
  'layers.kind.ichimoku': 'Ишимоку',
  'layers.kind.stochastic': 'Стохастик',
  'layers.kind.stoch_rsi': 'Стохастический RSI',
  'layers.kind.cci': 'CCI',
  'layers.kind.williams_r': 'Williams %R',
  'layers.kind.roc': 'Скорость изменения',
  'layers.kind.mfi': 'Индекс денежного потока',
  'layers.kind.cmf': 'Денежный поток Чайкина',
  'layers.kind.ad_line': 'Линия A/D',
  'layers.kind.rsi': 'RSI',
  'layers.kind.macd': 'MACD',
  'layers.kind.fibonacci': 'Фибоначчи',
  'layers.kind.pivot_points': 'Опорные точки',
  'layers.kind.anchored_vwap': 'Привязанный VWAP',

  // ── Glossary tooltip chrome (GlossaryTerm.tsx) ──
  'glossary.howComputedLabel': 'Как вычисляется',
  'glossary.whatItMeansLabel': 'Что это значит',
} satisfies Record<keyof typeof en, string> satisfies Catalog
