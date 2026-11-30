"""Isolated LIVE projection of the original SR predicates, never a new strategy.

Reuses the upstream evaluator and target ordering. Does not relabel live input as
synthetic/historical and does not export a research SR/E1 report or register an E5
source. Existing verified-calendar and closed-candle gates are always enforced.
"""
from datetime import datetime, timezone
from iat.demo_execution.policy import need, digest, number
from iat.intelligence.context import analyze_context
from iat.intelligence.sr_rejection import _evaluate_rules, empty_result, _opposition
from iat.intelligence.exit_intelligence import _targets
from iat.quality import assess_candles


class LiveStrategy:
    def __init__(self, adapter, calendar=None):
        self.adapter = adapter
        self.calendar = calendar
        self.current = dict(signal='WAIT', reason_codes=['NO_CLOSED_CONTEXT'], direction=None, structure=None)
        self.previous_cutoff = None
        self.previous_rows = {}
        self.originals = {}
        self.last_context = None

    def update(self):
        a = self.adapter
        now = a.clock()
        rows = {}
        for name, tf in (('M1',a.sdk.TIMEFRAME_M1),('M5',a.sdk.TIMEFRAME_M5)):
            data = a.call('copy_rates_from_pos', 'XAUUSD', tf, 1, 300)
            need(data is not None and len(data) == 300, 'CLOSED_HISTORY_INCOMPLETE')
            rows[name] = [dict(timestamp=datetime.fromtimestamp(int(r['time']),tz=timezone.utc).isoformat(),
                               **{key:float(r[key]) for key in ('open','high','low','close')}) for r in data]
            # Whole provider array is checked before prefixing; never discard forming bars.
            quality = assess_candles(rows[name], name, now, session_calendar=self.calendar, expected_count=300)
            need(quality.valid, quality.diagnostics[0].code)
            for r in rows[name]:
                key = (name,r['timestamp']); value = digest(r)
                need(key not in self.previous_rows or self.previous_rows[key] == value, 'LIVE_CANDLE_REVISION_REQUIRES_RESTART_REVIEW')
        # Live context deliberately cannot use a calendar-free research escape hatch.
        need(self.calendar is not None, 'EXPERIMENT_SESSION_ASSURANCE_UNAVAILABLE')
        from datetime import timedelta
        at = datetime.fromisoformat(rows['M1'][-1]['timestamp'])+timedelta(minutes=1)
        need(0 <= (now-at).total_seconds() <= 30, 'STRUCTURAL_ANALYSIS_STALE')
        need(self.previous_cutoff is None or at >= self.previous_cutoff, 'CANDLE_CLOCK_BACKWARD')
        if self.previous_cutoff == at:
            return self.current
        context = analyze_context('XAUUSD', rows['M1'], rows['M5'], at, provenance='VALIDATED_LIVE', calendar=self.calendar)
        need(context.data_quality['valid'], 'LIVE_CONTEXT_QUALITY_BLOCKED')
        inputs = dict(session_snapshot=self.calendar.public_state(at)) if getattr(self.calendar,'version',1) == 2 else {}
        # This is a private compatibility mapping for pure predicates, NOT a
        # market-view/research report. No synthetic/historical provenance override.
        state = self.calendar.public_state(at) if getattr(self.calendar,'version',1) == 2 else None
        need(state is not None and state['verification'] == 'VERIFIED_DECLARATIONS'
             and state['permissions']['broker_permissions_verified'] is True
             and state['permissions']['phase'] == 'FULL_TRADING', 'EXPERIMENT_SESSION_ASSURANCE_UNAVAILABLE')
        view = dict(sha256=digest(context.to_dict()), bindings=dict(context=digest(context.to_dict())),
                    restrictions=dict(data_quality=context.data_quality,session=state,missing_timeframes=[]))
        base = empty_result()
        base.update(symbol='XAUUSD',evaluation_at_utc=context.analysis_at,provenance=context.provenance)
        result = _evaluate_rules(context,base,view,digest(rows))
        need(result['status'] == 'EVALUATED', 'ORIGINAL_SR_RULES_BLOCKED')
        self.last_context = context
        self.previous_cutoff = at
        self.previous_rows = {(tf,r['timestamp']):digest(r) for tf,rs in rows.items() for r in rs}
        qualified = [r for r in result['evaluations'] if r['state'] == 'QUALIFIED']
        self.current = dict(signal='WAIT', reason_codes=result['reason_codes'] or ['NO_UNIQUE_NEW_QUALIFICATION'],
                            direction=context.context['classification'], structure=context.context,
                            context_sha256=digest(context.to_dict()), strategy_id='SR_REJECTION_M1_CONFIRMATION',rule_version='1.0.0')
        a.plan = None
        if len(qualified) == 1:
            r = qualified[0]
            targets = _targets(r, result['current_bar']['close'], at)
            if not targets:
                self.current['reason_codes'] = ['ORIGINAL_STRUCTURAL_TARGET_UNAVAILABLE']; return self.current
            buy = r['direction'] == 'BULLISH'
            tol = number(context.configuration['break_tolerance'])
            # Same frozen zone-loss boundary and nearest opposing-zone contact as
            # E2. No fixed-duration exit and no invented reward/risk target.
            sl = number(r['zone']['lower'])-tol if buy else number(r['zone']['upper'])+tol
            tp = number(targets[0]['lower'] if buy else targets[0]['upper'])
            token = object(); a.plan = token
            plan = dict(_producer=token, at=at.isoformat(), setup_id=r['setup_id'], side='BUY' if buy else 'SELL',
                        sl=str(sl),tp=str(tp), supporting_evidence=r['supporting_evidence'],
                        contradictory_evidence=r['contradictory_evidence'], conditions=r['conditions'],
                        zone=r['zone'], target=targets[0], tolerance=str(tol), context_sha256=digest(context.to_dict()))
            self.originals[r['setup_id']] = {k:v for k,v in plan.items() if k != '_producer'}
            self.current.update(signal=plan['side'],reason_codes=['ORIGINAL_SR_PREDICATES_QUALIFIED'],plan=plan)
        a.ledger.record('MARKET_ASSESSMENT', {k:v for k,v in self.current.items() if k != 'plan'})
        return self.current

    def structural_exit(self):
        """Exit only on original zone loss / fresh opposing CHoCH at a closed M1.

        Broker stops/targets remain active independently. No timer exit exists.
        Frozen metadata comes from the durable entry intent reasoning, not a new
        strategy after restart. Missing source state blocks new entries.
        """
        a = self.adapter; c = self.last_context
        if c is None: return
        now = a.clock()
        cutoff = datetime.fromisoformat(c.analysis_at)
        need(0 <= (now-cutoff).total_seconds() <= 30, 'STRUCTURAL_ANALYSIS_STALE')
        for row in a.ledger.rows():
            if row['state'] != 'OPEN': continue
            # Frozen original plan is recovered from durable learning events.
            with a.ledger.db() as db:
                events = [__import__('json').loads(r[0])['data'] for r in db.execute("SELECT body FROM events WHERE json_extract(body,'$.event')='ENTRY_REASONING'")]
            originals = [p for p in events if digest([a.config.sha256,p['setup_id'],p['side']]) == row['id']]
            need(len(originals) == 1, 'ORIGINAL_ENTRY_REASONING_UNAVAILABLE')
            p = originals[0]; bullish = p['side'] == 'BUY'
            if cutoff <= datetime.fromisoformat(p['at']): continue
            bars = [s for s in c.interpretations['source_registry'].values() if s['kind']=='CANDLE' and s['timeframe']=='M1']
            bar = max(bars,key=lambda s:s['available_at'])
            need(datetime.fromisoformat(bar['available_at']) == cutoff, 'CURRENT_CLOSED_M1_REQUIRED')
            close = number(bar['ohlc']['close'])
            lost = close < number(p['sl']) if bullish else close > number(p['sl'])
            opposing = _opposition(c,'BULLISH' if bullish else 'BEARISH')
            target = p.get('target')
            contact = target is not None and (number(bar['ohlc']['high']) >= number(target['lower']) if bullish else number(bar['ohlc']['low']) <= number(target['upper']))
            reasons = (["FROZEN_ZONE_LOST"] if lost else []) + (["FRESH_OPPOSING_M1_CHOCH"] if opposing else []) + (["FROZEN_STRUCTURAL_TARGET_CONTACT"] if contact else [])
            if reasons:
                # Simultaneous OHLC observations do not establish intrabar event order.
                a.close_position('+'.join(sorted(reasons)))
