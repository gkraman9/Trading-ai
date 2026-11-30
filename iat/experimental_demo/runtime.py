"""Single SDK owner; HTTP handlers enqueue controls and read detached snapshots."""
from copy import deepcopy
from queue import Queue, Empty, Full
from threading import Lock
from datetime import datetime, timezone
from decimal import Decimal
from iat.demo_execution.policy import Blocked, number, need
from iat.experimental_demo.strategy import LiveStrategy


class Runtime:
    def __init__(self, adapter, calendar=None):
        self.adapter = adapter
        self.strategy = LiveStrategy(adapter, calendar)
        self.queue = Queue(maxsize=16)
        self.lock = Lock()
        self.snapshot = dict(status='STARTING', signal='WAIT', execution_allowed=False)
        self.peak = Decimal('50')
        self.drawdown = Decimal(0)
        self.previous_time = None
        # Recover sampled drawdown high water; no automatic capital resets.
        with adapter.ledger.db() as db:
            adapter.ledger.verify(db)
            for row in db.execute("SELECT body FROM events WHERE json_extract(body,'$.event')='EQUITY_OBSERVATION'"):
                d = __import__('json').loads(row[0])['data']
                self.peak = max(self.peak,number(d['peak']))
                self.drawdown = max(self.drawdown,number(d['maximum_drawdown']))

    def latest(self):
        with self.lock: return deepcopy(self.snapshot)

    def enqueue(self, command):
        try: self.queue.put_nowait(command); return True
        except Full: return False

    def tick(self):
        a = self.adapter
        now = a.clock()
        result = dict(version=1, mode='PERSONAL_EXPERIMENTAL_DEMO', signal='WAIT', execution_allowed=False,
                      historical_validation='PENDING', historical_comparisons='NOT_RUN', historical_performance='UNMEASURED',
                      qualification='DATA_NOT_QUALIFIED', exness_calendar='BLOCKED',
                      demo_verified=False, account_identity_verified=False, status='BLOCKED', reason_codes=[],
                      evaluation_at_utc=now.isoformat(), entry_price=None, sl=None, tp=None,
                      floating_pnl=None, balance=None, equity=None, trade_duration_seconds=None,
                      entry_signal='WAIT', formal_context_mode='READ_ONLY_SHADOW')
        try:
            if self.previous_time is not None and now < self.previous_time:
                a.entries=False; a.emergency=True; raise Blocked('UTC_CLOCK_BACKWARD')
            self.previous_time=now
            for _ in range(16):
                try: command = self.queue.get_nowait()
                except Empty: break
                a.command(command)
            account = a.guard()
            result.update(demo_verified=True,account_identity_verified=True,balance=str(number(account.balance)),equity=str(number(account.equity)))
            # Entry pause never suspends position reconciliation.
            a.reconcile()
            strategy_error = None
            submitted = False
            decision_reasons = ['NO_ENTRY_ATTEMPT']
            result['entry_attempt_outcome'] = 'NOT_ATTEMPTED'
            try:
                market = self.strategy.update()
                result['market'] = {k:v for k,v in market.items() if k != 'plan'}
                plan = market.get('plan')
                decision_reasons = market['reason_codes']
                if plan:
                    result.update(entry_signal=plan['side'],sl=plan['sl'],tp=plan['tp'])
                    if a.entries:
                        submitted = a.submit(plan)
                        result['entry_attempt_outcome'] = 'FILLED_VERIFIED' if submitted else 'REJECTED_OR_UNRESOLVED'
                        decision_reasons = [a.reason]
                    else:
                        decision_reasons = ['NEW_ENTRIES_PAUSED_OR_EMERGENCY']
                self.strategy.structural_exit()
            except Blocked as exc:
                strategy_error=exc.code; a.plan=None
            positions,_=a.inventory()
            owned_ids={r['position_id'] for r in a.ledger.rows() if r['state']=='OPEN'}
            owned=[p for p in positions if getattr(p,'identifier',None) in owned_ids and p.magic==a.config.magic and p.symbol=='XAUUSD']
            floating=sum((number(p.profit)+number(p.swap) for p in owned),Decimal(0))
            result['floating_pnl']=str(floating)
            if owned:
                p=owned[0]
                result.update(entry_price=str(number(p.price_open)),sl=str(number(p.sl)),tp=str(number(p.tp)),
                              trade_duration_seconds=max(0,now.timestamp()-p.time))
            metrics=a.metrics(); need(metrics['history_complete'], 'DEAL_HISTORY_UNAVAILABLE'); result.update(metrics)
            virtual=Decimal('50')+number(metrics['closed_pnl'])+number(metrics['open_realized_cashflow'])+floating
            self.peak=max(self.peak,virtual);self.drawdown=max(self.drawdown,self.peak-virtual)
            result.update(experimental_virtual_equity=str(virtual),maximum_drawdown=str(self.drawdown),
                          drawdown_scope='SAMPLED_POSITION_LINKED_EQUITY_EXCLUDES_UNALLOCATED_CHARGES',
                          execution_latency_ms=a.latency_ms,broker_error=a.last_error,
                          new_entries_enabled=a.entries,emergency_latched=a.emergency,
                          execution_armed=a.armed,status='MONITORING',reason_codes=[strategy_error] if strategy_error else decision_reasons)
            # Candidate direction is separate from this snapshot's action decision.
            # A risk rejection or existing position never surfaces as permission.
            result['signal']=result['entry_signal'] if submitted and not strategy_error else 'WAIT'
            result['execution_allowed']=bool(submitted and not strategy_error)
            a.ledger.record('EQUITY_OBSERVATION',dict(equity=str(virtual),peak=str(self.peak),maximum_drawdown=str(self.drawdown)))
        except Blocked as exc:
            a.entries=False; a.last_error=exc.code
            result.update(reason_codes=[exc.code],new_entries_enabled=False,emergency_latched=a.emergency,execution_armed=a.armed)
            try: a.ledger.record('RUNTIME_BLOCK',dict(reason_code=exc.code))
            except Exception: pass
        except Exception:
            a.entries=False;a.emergency=True
            result['reason_codes']=['RUNTIME_FAILED_CLOSED_CHECK_TERMINAL_PROTECTION']
        with self.lock: self.snapshot=deepcopy(result)
        return result
