export type Lang = "ar" | "en";

// [Arabic, English]. {x} is filled from the item's params.
export const T: Record<string, [string, string]> = {
  scanner: ["الماسح", "Scanner"], signals: ["الإشارات", "Signals"], portfolio: ["المحفظة", "Portfolio"],
  analytics: ["الأداء", "Performance"], risk: ["المخاطر", "Risk"],
  paper_only: ["تداول ورقي فقط", "Paper only"],
  synthetic: ["بيانات مُولَّدة للعرض فقط. ليست أسعارًا حقيقية، ونتائجها لا تدل على شيء.", "Synthetic demo data. Not real prices; results here mean nothing."],
  new_york: ["نيويورك", "New York"], riyadh: ["الرياض", "Riyadh"],
  "phase.open": ["السوق مفتوح", "Market open"], "phase.premarket": ["ما قبل الافتتاح", "Premarket"],
  "phase.afterhours": ["ما بعد الإغلاق", "After hours"], "phase.closed": ["السوق مغلق", "Market closed"],
  data_age: ["عمر آخر شمعة", "Last bar age"], stale: ["بيانات متأخرة: الدخول متوقف", "Stale data: entries blocked"],
  offline: ["انقطع الاتصال بالخادم. تجري إعادة المحاولة", "Server connection lost. Retrying"], feed_down: ["مصدر البيانات غير متصل", "Data feed is down"],
  watchlist: ["قائمة المراقبة", "Watchlist"], movers: ["الأعلى زخمًا", "Top momentum"], symbol: ["الرمز", "Symbol"], price: ["السعر", "Price"],
  change: ["التغير", "Change"], gap: ["الفجوة", "Gap"], rvol: ["RVOL", "RVOL"], spread: ["السبريد", "Spread"], float: ["الأسهم الحرة", "Float"],
  volume: ["الحجم", "Volume"], score: ["تقييم الإعداد", "Setup score"], rsi: ["RSI", "RSI"], roc5: ["زخم 5 د", "5m momentum"],
  score_note: ["التقييم يقيس توفر الشروط، وليس احتمال الربح.", "The score measures how many conditions are met. It is not a probability of winning."],
  empty_watch: ["لا توجد أسهم مطابقة الآن. يعمل المسح من 4:00 صباحًا بتوقيت نيويورك.", "No matching stocks yet. Scanning starts at 4:00 AM New York time."],
  empty_signals: ["لم تصدر إشارات بعد. تظهر هنا الإشارات المقبولة والمحجوبة مع السبب.", "No signals yet. Accepted and blocked signals appear here with the reason."],
  empty_positions: ["لا توجد صفقات مفتوحة.", "No open positions."], empty_trades: ["لا توجد صفقات مغلقة بعد.", "No closed trades yet."],
  no_news: ["لا يوجد خبر معروف", "No known news"], news: ["الأخبار", "News"], halted: ["موقوف", "Halted"], cooldown: ["بعد توقف", "Post-halt"],
  entry: ["حد الدخول", "Entry limit"], stop: ["الوقف", "Stop"], target1: ["الهدف 1", "Target 1"], target2: ["الهدف 2", "Target 2"],
  net_rr: ["العائد/المخاطرة (صافي)", "Reward:risk (net)"], qty: ["الكمية", "Shares"], risk_usd: ["المخاطرة", "Risk"],
  reasons: ["أسباب الإشارة", "Why"], warnings: ["تحذيرات", "Warnings"], invalidation: ["تُلغى إذا", "Invalid if"], conditions: ["شروط الدخول", "Entry conditions"],
  unknown_inputs: ["بيانات غير متوفرة (صفر نقاط)", "Unknown inputs (0 points)"], blocked_by: ["سبب الحجب", "Blocked by"], freshness: ["حداثة البيانات", "Data freshness"],
  approve: ["نفّذ ورقيًا", "Paper trade"], reject: ["تجاهل", "Dismiss"], close: ["إغلاق", "Close"], closing: ["يُغلق", "Closing"],
  "status.submitted": ["أُرسلت ورقيًا", "Paper order sent"], "status.blocked": ["محجوبة", "Blocked"], "status.pending_approval": ["بانتظار موافقتك", "Needs approval"],
  "status.rejected": ["متجاهلة", "Dismissed"], "status.expired": ["انتهت", "Expired"],
  equity: ["رأس المال", "Equity"], cash: ["النقد", "Cash"], day_pnl: ["ربح/خسارة اليوم", "Day P&L"], open_positions: ["الصفقات المفتوحة", "Open positions"],
  working_orders: ["أوامر قيد التنفيذ", "Working orders"], closed_trades: ["الصفقات المغلقة", "Closed trades"], avg_entry: ["متوسط الدخول", "Avg entry"], unrealized: ["غير محقق", "Unrealized"],
  pnl: ["الصافي", "Net P&L"], exit: ["سبب الخروج", "Exit"], time: ["الوقت", "Time"], record_fill: ["سجّل التنفيذ", "Record fill"], fill_price: ["سعر التنفيذ", "Fill price"],
  manual_note: ["نفّذ الأمر بنفسك في تطبيق وسيطك ثم سجّل السعر والكمية الفعليين هنا.", "Place the order yourself in your broker's app, then record the real price and quantity here."],
  buy: ["شراء", "Buy"], sell: ["بيع", "Sell"],
  win_rate: ["نسبة الصفقات الرابحة", "Win rate"], profit_factor: ["معامل الربح", "Profit factor"], max_dd: ["أقصى تراجع", "Max drawdown"], expectancy: ["التوقع لكل صفقة", "Expectancy per trade"],
  sharpe: ["شارب", "Sharpe"], avg_rr: ["متوسط الربح/الخسارة", "Avg win / avg loss"], trades: ["عدد الصفقات", "Trades"], fees: ["الرسوم", "Fees"], ci: ["نطاق الثقة 95%", "95% interval"],
  wins: ["رابحة", "Won"], count: ["العدد", "Count"],
  equity_curve: ["منحنى رأس المال", "Equity curve"], paper_results: ["التداول الورقي", "Paper trading"], backtests: ["الاختبارات التاريخية", "Backtests"],
  no_backtests: ["لا توجد نتائج. شغّل falcon download ثم falcon walkforward ببيانات حقيقية.", "No results. Run falcon download, then falcon walkforward on real data."],
  in_sample: ["داخل العينة: لا يُعتمد عليه", "In-sample: not evidence"], out_sample: ["خارج العينة", "Out-of-sample"],
  "verdict.insufficient_sample": ["العينة صغيرة جدًا: لا يمكن استنتاج شيء", "Sample too small: no conclusion possible"],
  "verdict.positive_in_sample_period": ["موجبة في الفترة المختبرة فقط، ولا تضمن المستقبل", "Positive over the tested period only. No promise about the future"],
  "verdict.negative": ["خاسرة بعد التكاليف", "Losing after costs"], "verdict.indistinguishable_from_zero": ["لا تختلف إحصائيًا عن الصفر", "Statistically indistinguishable from zero"],
  "by.setup": ["حسب النموذج", "By setup"], "by.time_of_day": ["حسب وقت اليوم", "By time of day"], "by.exit": ["حسب الخروج", "By exit"], "by.market": ["حسب حالة السوق", "By market condition"],
  "by.score": ["حسب التقييم", "By score"], "by.price": ["حسب السعر", "By price"],
  open_30m: ["أول 30 دقيقة", "First 30 min"], morning: ["الصباح", "Morning"], midday: ["منتصف اليوم", "Midday"], afternoon: ["بعد الظهر", "Afternoon"], unknown: ["غير معروف", "Unknown"],
  spy_above_20d: ["SPY فوق متوسط 20 يومًا", "SPY above 20-day avg"], spy_below_20d: ["SPY تحت متوسط 20 يومًا", "SPY below 20-day avg"],
  kill: ["إيقاف طارئ", "Kill switch"], kill_help: ["يلغي الأوامر، ويغلق كل الصفقات، ويمنع أي دخول جديد حتى تعيد التفعيل بنفسك.", "Cancels orders, closes every position and blocks entries until you re-enable trading."],
  kill_confirm: ["اضغط مرة أخرى للتأكيد", "Press again to confirm"], killed: ["الإيقاف الطارئ مُفعّل", "Kill switch is on"], release: ["إعادة التفعيل", "Re-enable trading"],
  day_stopped: ["توقف التداول اليوم", "Trading stopped for today"], daily_limit: ["حد الخسارة اليومي", "Daily loss limit"], risk_trade: ["المخاطرة لكل صفقة", "Risk per trade"], trades_today: ["صفقات اليوم", "Trades today"],
  losses_row: ["خسائر متتالية", "Losses in a row"], filters: ["ما الذي منع الإعدادات اليوم", "What filtered setups out"], settings: ["الإعدادات", "Settings"], save: ["حفظ الإعدادات", "Save settings"], saved: ["حُفظت الإعدادات", "Settings saved"],
  activity: ["سجل الأحداث", "Activity"], login: ["أدخل رمز الوصول", "Enter the access token"], login_btn: ["دخول", "Sign in"], login_bad: ["الرمز غير صحيح", "Wrong token"],
  request_failed: ["تعذر تنفيذ الطلب", "The request failed"],
  "s.capital": ["رأس المال ($)", "Capital ($)"], "s.risk_per_trade_pct": ["المخاطرة لكل صفقة (%)", "Risk per trade (%)"], "s.max_daily_loss_pct": ["حد الخسارة اليومي (%)", "Max daily loss (%)"],
  "s.max_consecutive_losses": ["أقصى خسائر متتالية", "Max consecutive losses"], "s.max_positions": ["أقصى صفقات متزامنة", "Max simultaneous positions"], "s.max_trades_per_day": ["أقصى صفقات يوميًا", "Max trades per day"],
  "s.max_position_pct": ["أقصى حجم للصفقة (% من رأس المال)", "Max position (% of equity)"], "s.max_entry_slippage_pct": ["أقصى انزلاق للدخول (%)", "Max entry slippage (%)"],
  "s.min_price": ["أدنى سعر ($)", "Min price ($)"], "s.max_price": ["أعلى سعر ($)", "Max price ($)"], "s.min_score": ["أدنى تقييم", "Min score"], "s.min_rvol": ["أدنى RVOL", "Min RVOL"],
  "s.max_spread_pct": ["أقصى سبريد (%)", "Max spread (%)"], "s.min_net_rr": ["أدنى عائد/مخاطرة صافٍ", "Min net reward:risk"], "s.opening_range_minutes": ["دقائق نطاق الافتتاح", "Opening range (min)"], "s.max_hold_min": ["أقصى مدة للصفقة (دقيقة)", "Max hold (min)"],
  "s.model": ["نموذج الرسوم", "Fee model"], sahm: ["سهم كابيتال", "Sahm Capital"], alpaca: ["Alpaca (بلا عمولة)", "Alpaca (no commission)"],
  // reasons, warnings, conditions
  "i.orb_break": ["أغلق فوق أعلى نطاق أول {minutes} دقائق ({level})", "Closed above the {minutes}-minute opening range high ({level})"], "i.hod_break": ["اخترق أعلى سعر في اليوم ({level}) بعد {bars} شمعة", "Broke the high of day ({level}) after {bars} bars"],
  "i.ema_pullback": ["ارتد من متوسط EMA 9 ({ema9})", "Bounced off the 9 EMA ({ema9})"], "i.rvol": ["حجم التداول {x} ضعف المعتاد لهذا الوقت", "Volume {x}x normal for this time of day"], "i.volume_spike": ["حجم الشمعة {x} ضعف متوسط 20 شمعة", "Bar volume {x}x its 20-bar average"],
  "i.above_vwap": ["السعر فوق VWAP ({vwap})", "Above VWAP ({vwap})"], "i.ema_trend": ["EMA 9 فوق EMA 20", "9 EMA above 20 EMA"], "i.gap": ["فجوة صاعدة {pct}%", "Gapped up {pct}%"],
  "i.resistance": ["مقاومة قريبة عند {level} قبل الهدف 1", "Resistance at {level}, before target 1"], "i.overbought": ["تشبع شرائي (RSI {rsi})", "Overbought (RSI {rsi})"], "i.float_unknown": ["عدد الأسهم الحرة غير معروف", "Float unknown"], "i.no_catalyst": ["لا يوجد خبر معروف يفسر الحركة", "No known news behind the move"],
  "i.stop_hit": ["وصل السعر إلى {price}", "Price trades at {price}"], "i.close_below_vwap": ["أغلق تحت VWAP ({price})", "Closes below VWAP ({price})"], "i.unfilled": ["لم يُنفذ خلال المهلة (بالدقائق: {n})", "Not filled within {n} min"], "i.halt_or_offering": ["توقف التداول أو صدر خبر طرح أسهم", "Trading halts or an offering is announced"], "i.max_hold": ["مرت {minutes} دقيقة", "{minutes} minutes pass"],
  "i.limit_at_or_below": ["أمر محدد عند {price} أو أقل", "Limit order at {price} or lower"], "i.within_bars": ["مهلة التنفيذ بعد الإشارة بالدقائق: {n}", "Within {n} minutes of the signal"], "i.spread_below": ["السبريد أقل من {pct}%", "Spread under {pct}%"],
  // filters and blocks
  "b.kill_switch": ["الإيقاف الطارئ", "Kill switch"], "b.daily_loss": ["حد الخسارة اليومي", "Daily loss limit"], "b.daily_loss_budget": ["قد تتجاوز حد الخسارة اليومي", "Could exceed the daily loss limit"], "b.consecutive_losses": ["خسائر متتالية", "Consecutive losses"], "b.no_averaging_down": ["لا تعزيز لصفقة قائمة", "No adding to a position"],
  "b.max_positions": ["عدد الصفقات المتزامنة", "Max positions"], "b.max_trades": ["حد الصفقات اليومي", "Max trades per day"], "b.cooldown": ["فترة انتظار بعد خروج", "Cooldown after an exit"], "b.expired": ["انتهت صلاحيتها", "Expired"], "b.halt": ["توقف تداول", "Trading halt"], "b.size_zero": ["الحجم المسموح صفر", "Allowed size is zero"], "b.bad_levels": ["مستويات غير منطقية", "Inconsistent levels"],
  "b.risk_per_trade": ["مخاطرة الصفقة", "Risk per trade"], "b.position_size": ["حجم الصفقة", "Position size"], "b.net_rr": ["العائد لا يغطي التكاليف والمخاطرة", "Reward too small after costs"], "b.stale_quote": ["سعر العرض/الطلب متأخر", "Stale quote"], "b.stale_bars": ["شموع متأخرة", "Stale bars"], "b.spread": ["السبريد واسع", "Spread too wide"], "b.slippage": ["تجاوز السعر حد الدخول", "Price ran past the limit"], "b.broker_error": ["رفض الوسيط الأمر", "Broker refused the order"],
  "b.price_range": ["خارج نطاق السعر", "Outside the price range"], "b.entry_window": ["خارج وقت الدخول", "Outside entry hours"], "b.rvol": ["RVOL منخفض", "Low RVOL"], "b.dollar_volume": ["سيولة منخفضة", "Low liquidity"], "b.below_vwap": ["تحت VWAP", "Below VWAP"], "b.dilution_news": ["خبر طرح أو شطب", "Offering or delisting news"], "b.score": ["تقييم منخفض", "Low score"], "b.atr_unknown": ["ATR غير متوفر", "ATR unavailable"], "b.stop_too_wide": ["الوقف بعيد جدًا", "Stop too wide"],
  // exits
  "x.stop": ["الوقف", "Stop"], "x.target1": ["الهدف 1", "Target 1"], "x.target2": ["الهدف 2", "Target 2"], "x.breakeven": ["نقطة التعادل", "Breakeven"], "x.max_hold": ["انتهاء المدة", "Max hold"], "x.flat_by_close": ["قبل الإغلاق", "Flat by close"], "x.manual": ["يدوي", "Manual"], "x.kill_switch": ["إيقاف طارئ", "Kill switch"], "x.daily_loss": ["حد الخسارة", "Daily loss"], "x.end_of_data": ["نهاية البيانات", "End of data"], "x.unprotected": ["صفقة بلا وقف", "No resting stop"], "x.overnight": ["بقيت لليوم التالي", "Held overnight"],
  // components
  "c.rvol": ["RVOL", "RVOL"], "c.momentum": ["الزخم", "Momentum"], "c.volume_spike": ["قفزة الحجم", "Volume spike"], "c.trend": ["الاتجاه", "Trend"], "c.alignment_5m": ["توافق 5 دقائق", "5m alignment"], "c.catalyst": ["الخبر", "Catalyst"], "c.gap": ["الفجوة", "Gap"], "c.float": ["الأسهم الحرة", "Float"], "c.liquidity": ["السيولة", "Liquidity"],
  // events
  "e.kill_switch": ["تفعيل الإيقاف الطارئ", "Kill switch pressed"], "e.kill_released": ["إعادة تفعيل التداول", "Trading re-enabled"], "e.settings_changed": ["تغيير الإعدادات", "Settings changed"], "e.halt": ["توقف تداول", "Trading halt"], "e.resume": ["استئناف التداول", "Trading resumed"], "e.ticket": ["تذكرة شراء جديدة", "New buy ticket"], "e.cancel_ticket": ["إلغاء تذكرة", "Ticket cancelled"], "e.exit_now": ["اخرج من الصفقة الآن", "Exit the position now"], "e.target_hit": ["وصل إلى الهدف", "Target reached"], "e.foreign_positions": ["صفقات في الحساب لا يعرفها النظام", "Positions Falcon did not open"], "e.source_stopped": ["توقف مصدر البيانات", "Data source stopped"],
};

const show = (v: unknown) => (typeof v === "number" ? String(Math.round(v * 100) / 100) : String(v ?? "?"));

export function tr(lang: Lang, key: string, params?: Record<string, unknown>): string {
  const pair = T[key];
  const text = pair ? pair[lang === "ar" ? 0 : 1] : key.replace(/^[a-z]\./, "");
  return params ? text.replace(/\{(\w+)\}/g, (_, k) => show(params[k])) : text;
}
