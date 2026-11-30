"""Account-bound MT5 DEMO experiment; imports never initialize or submit anything.

MT5 does not offer atomic account-bound order_send. A dedicated terminal and no
account switching are operational prerequisites, not an atomicity guarantee.
"""
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from decimal import Decimal, ROUND_FLOOR
from contextlib import contextmanager
from pathlib import Path
from threading import RLock
import json
import sqlite3
import time

from iat.demo_execution.policy import Blocked, need, number, digest
from iat.demo_execution.readiness import fingerprint


@dataclass(frozen=True)
class ExperimentConfig:
    version: int
    expected_account_fingerprint: str
    max_spread_points: str
    max_deviation_points: int
    round_trip_cost_reserve_per_lot: str
    magic: int = 730058
    starting_capital: str = '50'
    risk_fraction: str = '0.01'

    def __post_init__(self):
        import re
        need(type(self.version) is int and self.version == 1, 'CONFIG_VERSION_INVALID')
        need(type(self.expected_account_fingerprint) is str and re.fullmatch('[a-f0-9]{64}', self.expected_account_fingerprint), 'DEMO_IDENTITY_REQUIRED')
        need(type(self.max_deviation_points) is int and 0 <= self.max_deviation_points <= 100, 'DEVIATION_INVALID')
        need(type(self.magic) is int and 100000 <= self.magic <= 2147483647, 'MAGIC_INVALID')
        need(type(self.max_spread_points) is str and number(self.max_spread_points) > 0, 'SPREAD_LIMIT_REQUIRED')
        need(type(self.round_trip_cost_reserve_per_lot) is str and number(self.round_trip_cost_reserve_per_lot) >= 0, 'EXPLICIT_COST_RESERVE_REQUIRED')
        need(self.starting_capital == '50' and self.risk_fraction == '0.01', 'FROZEN_EXPERIMENT_RISK')

    @property
    def sha256(self):
        return digest(asdict(self))


def private_path(path):
    p = Path(path).absolute()
    repo = Path(__file__).resolve().parents[2]
    need(not p.resolve().is_relative_to(repo) and not any(x.is_symlink() for x in (p, *p.parents)), 'PRIVATE_LOCAL_PATH_REQUIRED')
    need(not str(p).startswith(('//', '\\\\')), 'PRIVATE_LOCAL_PATH_REQUIRED')
    return p


class Ledger:
    """Exclusive process lease plus FULL-sync intent-before-side-effect transactions.

    Never adopts an unknown magic/comment. A crash leaves a durable unresolved
    intent. Reconciliation may identify it; absence is never automatic retry.
    """
    def __init__(self, directory, config):
        self.root = private_path(directory)
        self.root.mkdir(parents=True, exist_ok=True)
        need(not any(p.is_symlink() for p in self.root.iterdir()), 'PRIVATE_LOCAL_PATH_REQUIRED')
        self.lease = (self.root / 'experiment.lock').open('a+b')
        try:
            self.lease.seek(0)
            if __import__('os').name == 'nt':
                import msvcrt
                if self.lease.read(1) == b'':
                    self.lease.write(b'0'); self.lease.flush()
                self.lease.seek(0); msvcrt.locking(self.lease.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except Exception:
            self.lease.close(); raise Blocked('EXPERIMENT_ALREADY_RUNNING') from None
        self.path = self.root / 'experiment.sqlite3'
        need(not self.path.is_symlink(), 'PRIVATE_LOCAL_PATH_REQUIRED')
        self.config = config
        self.lock = RLock()
        try:
            with self.db() as db:
                db.execute('CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)')
                db.execute('CREATE TABLE IF NOT EXISTS intents(id TEXT PRIMARY KEY,state TEXT NOT NULL,body TEXT NOT NULL,ticket INTEGER,position_id INTEGER,created TEXT NOT NULL)')
                db.execute('CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY,body TEXT NOT NULL,sha TEXT NOT NULL)')
                row = db.execute("SELECT value FROM meta WHERE key='config'").fetchone()
                if row is None:
                    need(db.execute('SELECT count(*) FROM events').fetchone()[0] == 0, 'LEDGER_CORRUPT')
                    db.execute('INSERT INTO meta VALUES (?,?)', ('config', config.sha256))
                    self.event(db, 'INIT', {'config_sha256': config.sha256, 'virtual_capital': '50'})
                else:
                    need(row[0] == config.sha256, 'LEDGER_CONFIG_MISMATCH')
                self.verify(db)
        except Exception:
            self.close(); raise

    @contextmanager
    def db(self):
        with self.lock:
            db = sqlite3.connect(self.path, timeout=2, isolation_level=None)
            db.row_factory = sqlite3.Row
            try:
                db.execute('PRAGMA synchronous=FULL'); db.execute('BEGIN IMMEDIATE')
                yield db
                db.execute('COMMIT')
            except Exception:
                if db.in_transaction: db.execute('ROLLBACK')
                raise
            finally:
                db.close()

    def event(self, db, kind, data):
        last = db.execute('SELECT seq,sha FROM events ORDER BY seq DESC LIMIT 1').fetchone()
        body = dict(version=1, seq=1 if last is None else last['seq']+1,
                    previous=None if last is None else last['sha'], at=datetime.now(timezone.utc).isoformat(),
                    event=kind, data=data, scope='UNQUALIFIED_PERSONAL_DEMO_EXPERIMENT')
        db.execute('INSERT INTO events VALUES (?,?,?)', (body['seq'], json.dumps(body, sort_keys=True, allow_nan=False), digest(body)))

    def verify(self, db):
        need(db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok', 'LEDGER_CORRUPT')
        previous = None; count = 0; intents = {}
        for row in db.execute('SELECT * FROM events ORDER BY seq'):
            b = json.loads(row['body']); count += 1
            need(b['seq'] == count == row['seq'] and b['previous'] == previous and digest(b) == row['sha'], 'LEDGER_CORRUPT')
            previous = row['sha']
            if b['event'] == 'INTENT':
                d = b['data']; need(d['id'] not in intents, 'LEDGER_CORRUPT'); intents[d['id']] = d
            if b['event'] == 'STATE':
                d = b['data']; need(d['id'] in intents, 'LEDGER_CORRUPT'); intents[d['id']].update(d)
        rows = db.execute('SELECT * FROM intents').fetchall()
        need(len(rows) == len(intents), 'LEDGER_CORRUPT')
        for row in rows:
            d = intents[row['id']]
            need(row['state'] == d['state'] and row['ticket'] == d.get('ticket') and row['position_id'] == d.get('position_id')
                 and json.loads(row['body']) == d['request'] and row['created'] == d['created'], 'LEDGER_CORRUPT')
        need(count > 0, 'LEDGER_CORRUPT')

    def record(self, kind, data):
        with self.db() as db:
            self.verify(db); self.event(db, kind, data)

    def rows(self):
        with self.db() as db:
            self.verify(db); return [dict(r, request=json.loads(r['body'])) for r in db.execute('SELECT * FROM intents ORDER BY created,id')]

    def reserve(self, key, request, now):
        with self.db() as db:
            self.verify(db)
            need(db.execute('SELECT 1 FROM intents WHERE id=?', (key,)).fetchone() is None, 'DUPLICATE_SETUP')
            need(db.execute("SELECT 1 FROM intents WHERE state NOT IN ('CLOSED','REJECTED')").fetchone() is None, 'UNRESOLVED_INTENT')
            data = dict(id=key, state='SUBMITTING', request=request, ticket=None, position_id=None, created=now.isoformat())
            db.execute('INSERT INTO intents VALUES (?,?,?,?,?,?)', (key, 'SUBMITTING', json.dumps(request, sort_keys=True, allow_nan=False), None, None, data['created']))
            self.event(db, 'INTENT', data)

    def state(self, key, state, ticket=None, position_id=None):
        with self.db() as db:
            self.verify(db)
            db.execute('UPDATE intents SET state=?,ticket=?,position_id=? WHERE id=?', (state, ticket, position_id, key))
            self.event(db, 'STATE', dict(id=key, state=state, ticket=ticket, position_id=position_id))

    def close(self):
        if getattr(self, 'lease', None):
            self.lease.close(); self.lease = None


class DemoAdapter:
    """All SDK access is serialized by the runtime's single owner thread.

    No login/select-account/permission-changing calls. Strict per-call binding
    reduces, but cannot eliminate, external terminal account-switch races.
    """
    def __init__(self, sdk, config, ledger, *, clock=None, armed=False):
        self.sdk, self.config, self.ledger = sdk, config, ledger
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.armed = armed is True
        self.entries = False
        self.emergency = False
        with ledger.db() as db:
            ledger.verify(db)
            self.emergency = any(json.loads(r[0])['data'].get('command') == 'EMERGENCY' for r in db.execute("SELECT body FROM events WHERE json_extract(body,'$.event')='CONTROL'"))
        self.reason = 'EXECUTION_DISABLED'
        self.owner = __import__('threading').get_ident()
        self.last_quote_msc = None
        self.latency_ms = None
        self.last_error = None
        self.plan = None
        self._analysis_at = None

    def guard(self, *, permissions=False):
        need(__import__('threading').get_ident() == self.owner, 'SDK_OWNER_MISMATCH')
        a = self.sdk.account_info(); t = self.sdk.terminal_info()
        need(a is not None and t is not None and t.connected is True, 'TERMINAL_DISCONNECTED')
        need(type(getattr(self.sdk, 'ACCOUNT_TRADE_MODE_DEMO', None)) is int and self.sdk.ACCOUNT_TRADE_MODE_DEMO == 0
             and type(a.trade_mode) is int and a.trade_mode == 0, 'DEMO_ACCOUNT_REQUIRED')
        need(fingerprint(a.login, a.server, a.company) == self.config.expected_account_fingerprint, 'ACCOUNT_IDENTITY_MISMATCH')
        need('exness' in a.company.casefold() and a.currency == 'USD', 'BROKER_OR_CURRENCY_INVALID')
        # Hedging avoids a market close inadvertently netting against a manual position.
        need(type(a.margin_mode) is int and type(getattr(self.sdk,'ACCOUNT_MARGIN_MODE_RETAIL_HEDGING',None)) is int and a.margin_mode == self.sdk.ACCOUNT_MARGIN_MODE_RETAIL_HEDGING, 'DEDICATED_HEDGING_DEMO_REQUIRED')
        if permissions:
            need(self.armed, 'EXPLICIT_OPERATOR_ACTIVATION_REQUIRED')
            need(a.trade_allowed is True and a.trade_expert is True and t.trade_allowed is True and t.tradeapi_disabled is False, 'TRADING_PERMISSIONS_DISABLED')
        return a

    def call(self, name, *args, trading=False, **kwargs):
        self.guard(permissions=trading)
        if name == 'order_send':
            need(trading and args and type(args[0]) is dict, 'ORDER_SUBMISSION_CONTRACT_INVALID')
            request = args[0]
            # Intent writes may be slow. Recheck after all durable I/O, directly
            # before the side effect; no journal write occurs between this and send.
            q = self.quote()
            expected = q.ask if request['type'] == self.sdk.ORDER_TYPE_BUY else q.bid
            need(number(request['price']) == number(expected), 'PRICE_CHANGED_BEFORE_SUBMISSION')
            if 'position' not in request:
                need(self._analysis_at is not None and 0 <= (self.clock()-self._analysis_at).total_seconds() <= 30,
                     'STRUCTURAL_ANALYSIS_STALE')
        result = getattr(self.sdk, name)(*args, **kwargs)
        self.guard()
        return result

    def quote(self):
        q = self.call('symbol_info_tick', 'XAUUSD')
        now = self.clock()
        need(now.tzinfo is not None and now.utcoffset().total_seconds() == 0, 'UTC_REQUIRED')
        need(q is not None and type(q.time_msc) is int and type(q.time) is int and q.time_msc//1000 == q.time, 'QUOTE_TIMESTAMP_INVALID')
        age = now.timestamp() - q.time_msc/1000
        need(0 <= age <= 2, 'QUOTE_STALE_OR_FUTURE')
        need(self.last_quote_msc is None or q.time_msc >= self.last_quote_msc, 'QUOTE_CLOCK_BACKWARD')
        self.last_quote_msc = q.time_msc
        need(number(q.ask) >= number(q.bid) > 0, 'QUOTE_PRICE_INVALID')
        return q

    def symbol(self):
        s = self.call('symbol_info', 'XAUUSD')
        need(s is not None and s.visible is True and s.name == 'XAUUSD', 'SYMBOL_NOT_VISIBLE')
        need(number(s.trade_tick_size) > 0 and number(s.point) > 0 and number(s.volume_step) > 0
             and 0 < number(s.volume_min) <= number(s.volume_max), 'SYMBOL_SPEC_INVALID')
        return s

    def inventory(self):
        p = self.call('positions_get'); o = self.call('orders_get')
        need(p is not None and o is not None, 'BROKER_INVENTORY_UNAVAILABLE')
        return p, o

    def command(self, command):
        if command == 'PAUSE':
            self.entries = False
        elif command == 'EMERGENCY':
            self.entries = False; self.emergency = True
        elif command == 'START':
            self.guard(permissions=True)
            need(not self.emergency, 'EMERGENCY_LATCHED_RESTART_AND_RECONCILE')
            self.reconcile()
            need(not any(r['state'] not in ('CLOSED','REJECTED','OPEN') for r in self.ledger.rows()), 'UNRESOLVED_INTENT')
            self.entries = True
        elif command == 'CLOSE':
            self.entries = False
        else:
            raise Blocked('CONTROL_INVALID')
        self.ledger.record('CONTROL', dict(command=command))
        if command in ('CLOSE','EMERGENCY'):
            self.close_position('OPERATOR_'+command)

    def _capital(self):
        a = self.guard()
        metrics = self.metrics()
        need(metrics['history_complete'], 'DEAL_HISTORY_UNAVAILABLE')
        budget_base = min(Decimal('50'), Decimal('50')+number(metrics['closed_pnl']), number(a.balance), number(a.equity))
        need(budget_base > 0, 'EXPERIMENT_CAPITAL_EXHAUSTED')
        return budget_base * Decimal('.01')

    def prepare(self, plan):
        self.guard(permissions=True)
        need(self.entries and not self.emergency, 'NEW_ENTRIES_PAUSED')
        need(type(plan) is dict and plan.get('_producer') is self.plan and self.plan is not None, 'TRUSTED_STRATEGY_PLAN_REQUIRED')
        now = self.clock()
        need(0 <= (now-datetime.fromisoformat(plan['at'])).total_seconds() <= 30, 'STRUCTURAL_ANALYSIS_STALE')
        self._analysis_at = datetime.fromisoformat(plan['at'])
        need(plan['side'] in ('BUY','SELL'), 'STRATEGY_DIRECTION_INVALID')
        positions, orders = self.inventory()
        need(not any(p.symbol == 'XAUUSD' for p in positions) and not any(o.symbol == 'XAUUSD' for o in orders), 'SYMBOL_POSITION_OR_ORDER_EXISTS')
        q = self.quote(); s = self.symbol()
        need(s.trade_mode == getattr(self.sdk, 'SYMBOL_TRADE_MODE_FULL', 4), 'NEW_POSITION_NOT_PERMITTED')
        need(s.filling_mode & 1, 'FOK_UNSUPPORTED')
        tick = number(s.trade_tick_size); point = number(s.point)
        need((number(q.ask)-number(q.bid))/point <= number(self.config.max_spread_points), 'SPREAD_LIMIT')
        sl, tp = number(plan['sl']), number(plan['tp'])
        need(sl > 0 and tp > 0 and sl % tick == 0 and tp % tick == 0, 'STRUCTURAL_LEVEL_NOT_ON_TICK_GRID')
        distance = number(s.trade_stops_level)*point
        buy = plan['side'] == 'BUY'; price = number(q.ask if buy else q.bid)
        need((sl < number(q.bid) and number(q.bid)-sl >= distance and tp > price and tp-price >= distance) if buy
             else (sl > number(q.ask) and sl-number(q.ask) >= distance and tp < price and price-tp >= distance), 'INVALID_STOPS')
        side = self.sdk.ORDER_TYPE_BUY if buy else self.sdk.ORDER_TYPE_SELL
        # Worst permitted adverse entry deviation included; gaps can still exceed planned risk.
        worst_price = price + point*self.config.max_deviation_points*(1 if buy else -1)
        minimum = number(s.volume_min); step = number(s.volume_step)
        loss = self.call('order_calc_profit', side, 'XAUUSD', float(minimum), float(worst_price), float(sl))
        need(loss is not None and number(loss) < 0, 'STOP_LOSS_CALCULATION_UNAVAILABLE')
        per_lot = -number(loss)/minimum + number(self.config.round_trip_cost_reserve_per_lot)
        budget = self._capital()
        volume = (budget/per_lot/step).to_integral_value(rounding=ROUND_FLOOR)*step
        volume = min(volume, (number(s.volume_max)/step).to_integral_value(rounding=ROUND_FLOOR)*step)
        need(volume >= minimum and volume > 0 and volume*per_lot <= budget, 'MINIMUM_LOT_EXCEEDS_RISK')
        margin = self.call('order_calc_margin', side, 'XAUUSD', float(volume), float(price))
        need(margin is not None and 0 <= number(margin) <= min(number(self.guard().margin_free), budget/Decimal('.01')), 'INSUFFICIENT_MARGIN')
        key = digest([self.config.sha256, plan['setup_id'], plan['side']])
        request = dict(action=self.sdk.TRADE_ACTION_DEAL, symbol='XAUUSD', type=side, volume=float(volume),
                       price=float(price), sl=float(sl), tp=float(tp), deviation=self.config.max_deviation_points,
                       magic=self.config.magic, comment='IATD'+key[:20], type_filling=self.sdk.ORDER_FILLING_FOK,
                       type_time=self.sdk.ORDER_TIME_GTC)
        return key, request

    def submit(self, plan):
        key = None
        try:
            key, request = self.prepare(plan)
            check = self.call('order_check', request, trading=True)
            need(check is not None and check.retcode == 0, 'ORDER_CHECK_REJECTED')
            # Re-evaluate all market/account/risk inputs after order_check.
            key2, fresh = self.prepare(plan)
            need(key2 == key and fresh == request, 'MARKET_CHANGED_REQUALIFICATION_REQUIRED')
            clean = {k:v for k,v in plan.items() if k != '_producer'}
            self.ledger.record('ENTRY_REASONING', clean)
            self.ledger.reserve(key, request, self.clock())
            try:
                # Revalidate account, inventory, sizing/specifications and margin
                # after the durable reservation, as in the original rehearsal flow.
                final_key, final_request = self.prepare(plan)
                need(final_key == key and final_request == request, 'MARKET_CHANGED_REQUALIFICATION_REQUIRED')
                start = time.monotonic()
                result = self.call('order_send', request, trading=True)
                self.latency_ms = (time.monotonic()-start)*1000
                self.ledger.record('BROKER_RESULT', dict(intent=key, retcode=getattr(result,'retcode',None)))
                # Every response, including rejection, reconciles broker state. No retry.
                self.ledger.state(key, 'UNKNOWN')
                self.reconcile()
                if result is None or getattr(result,'retcode',None) not in (self.sdk.TRADE_RETCODE_DONE,):
                    raise Blocked('SUBMISSION_REQUIRES_RECONCILIATION')
                row = next(r for r in self.ledger.rows() if r['id'] == key)
                need(row['state'] == 'OPEN', 'FILL_OR_PROTECTION_UNVERIFIED')
                self.reason = 'POSITION_OPEN_VERIFIED'
            except Exception:
                self.entries = False; self.reason = 'SUBMISSION_UNCERTAIN_NO_RETRY'
                raise Blocked('SUBMISSION_UNCERTAIN_NO_RETRY') from None
        except Blocked as exc:
            self.reason = exc.code; self.last_error = exc.code
            self.ledger.record('REJECTED_OPPORTUNITY', dict(reason_code=exc.code, setup_id=plan.get('setup_id')))
            return False
        return True

    def _deals(self, row):
        start = datetime.fromisoformat(row['created'])
        deals = self.call('history_deals_get', start, self.clock())
        need(deals is not None, 'DEAL_HISTORY_UNAVAILABLE')
        return deals

    def reconcile(self):
        positions, orders = self.inventory()
        rows = self.ledger.rows()
        known_tickets = {r['ticket'] for r in rows if r['ticket']}
        need(not any(p.magic == self.config.magic and p.ticket not in known_tickets for p in positions)
             or any(r['state'] in ('SUBMITTING','UNKNOWN') for r in rows), 'UNOWNED_MAGIC_POSITION')
        for row in rows:
            if row['state'] in ('CLOSED','REJECTED'): continue
            request = row['request']
            if any(o.magic == self.config.magic for o in orders):
                self.entries = False; raise Blocked('PENDING_ORDER_UNRESOLVED')
            deals = self._deals(row)
            entry = [d for d in deals if d.symbol == 'XAUUSD' and d.magic == self.config.magic
                     and d.comment == request['comment'] and d.entry == self.sdk.DEAL_ENTRY_IN]
            if row['position_id'] is None:
                if len(entry) != 1:
                    self.entries = False; raise Blocked('SUBMISSION_UNCERTAIN_NO_RETRY')
                pid = entry[0].position_id
            else:
                pid = row['position_id']
            p = [p for p in positions if getattr(p,'identifier',None) == pid]
            if p:
                need(len(p) == 1, 'POSITION_ID_AMBIGUOUS')
                p = p[0]
                need(row['state'] != 'CLOSING', 'CLOSE_UNCERTAIN_NO_RETRY')
                need(p.symbol == 'XAUUSD' and p.magic == self.config.magic and p.type == request['type'], 'POSITION_OWNERSHIP_MISMATCH')
                if (entry and number(entry[0].volume) != number(request['volume'])) or number(p.volume) != number(request['volume']) or number(p.sl) != number(request['sl']) or number(p.tp) != number(request['tp']):
                    self.entries = False; self.ledger.state(row['id'], 'PROTECTION_UNVERIFIED', p.ticket, pid)
                    raise Blocked('FILL_OR_PROTECTION_UNVERIFIED')
                if abs(number(p.price_open)-number(request['price'])) > number(self.symbol().point)*self.config.max_deviation_points:
                    self.entries = False; self.ledger.state(row['id'], 'PROTECTION_UNVERIFIED', p.ticket, pid)
                    raise Blocked('FILL_SLIPPAGE_EXCEEDED')
                self.ledger.record('FILL_AND_PROTECTION', dict(intent=row['id'], price=str(number(p.price_open)),volume=str(number(p.volume)),sl=str(number(p.sl)),tp=str(number(p.tp))))
                self.ledger.state(row['id'], 'OPEN', p.ticket, pid)
            else:
                exits = [d for d in deals if d.position_id == pid and d.entry in (self.sdk.DEAL_ENTRY_OUT, getattr(self.sdk,'DEAL_ENTRY_OUT_BY',3))]
                need(exits and sum((number(d.volume) for d in exits), Decimal(0)) == number(request['volume']), 'POSITION_OUTCOME_UNRESOLVED')
                self.ledger.state(row['id'], 'CLOSED', row['ticket'], pid)
                self.ledger.record('EXIT_CONFIRMED', dict(intent=row['id'], reason='BROKER_DEALS', realized=str(sum((number(d.profit)+number(d.commission)+number(d.swap)+number(d.fee) for d in deals if d.position_id == pid),Decimal(0)))))

    def close_position(self, reason):
        self.guard(permissions=True)
        try:
            self.reconcile()
        except Blocked as exc:
            # Known-ticket emergency reduction remains possible if fills/stops
            # differ. Unknown identity or an uncertain prior close never retries.
            need(exc.code in ('FILL_OR_PROTECTION_UNVERIFIED','FILL_SLIPPAGE_EXCEEDED'), exc.code)
        rows = [r for r in self.ledger.rows() if r['state'] in ('OPEN','PROTECTION_UNVERIFIED')]
        need(len(rows) <= 1, 'POSITION_LIMIT_BREACH')
        if not rows: return
        row = rows[0]
        p = self.call('positions_get', ticket=row['ticket'])
        need(p is not None and len(p) == 1 and p[0].identifier == row['position_id'] and p[0].magic == self.config.magic and p[0].symbol == 'XAUUSD', 'POSITION_OWNERSHIP_MISMATCH')
        p = p[0]; q = self.quote()
        request = dict(action=self.sdk.TRADE_ACTION_DEAL, symbol='XAUUSD', position=p.ticket,
                       type=self.sdk.ORDER_TYPE_SELL if p.type == self.sdk.ORDER_TYPE_BUY else self.sdk.ORDER_TYPE_BUY,
                       volume=p.volume, price=q.bid if p.type == self.sdk.ORDER_TYPE_BUY else q.ask,
                       deviation=self.config.max_deviation_points, magic=self.config.magic,
                       comment='IATC'+row['id'][:20], type_filling=self.sdk.ORDER_FILLING_FOK, type_time=self.sdk.ORDER_TIME_GTC)
        check = self.call('order_check', request, trading=True)
        need(check is not None and check.retcode == 0, 'CLOSE_CHECK_REJECTED')
        again = self.call('positions_get', ticket=p.ticket)
        need(again is not None and len(again) == 1 and again[0].identifier == p.identifier and again[0].magic == self.config.magic and again[0].volume == p.volume, 'POSITION_CHANGED_BEFORE_CLOSE')
        latest = self.quote()
        need((latest.bid if p.type == self.sdk.ORDER_TYPE_BUY else latest.ask) == request['price'], 'CLOSE_PRICE_CHANGED')
        self.ledger.record('EXIT_REASONING', dict(intent=row['id'], reason=reason))
        self.ledger.state(row['id'], 'CLOSING', row['ticket'], row['position_id'])
        try:
            result = self.call('order_send', request, trading=True)
            self.ledger.record('CLOSE_RESULT', dict(intent=row['id'], retcode=getattr(result,'retcode',None)))
        finally:
            self.entries = False
        self.reconcile()

    def metrics(self):
        rows = self.ledger.rows()
        totals = []; history_complete = True; open_cashflow = Decimal(0)
        for row in rows:
            if row['position_id'] is None: continue
            deals = self._deals(row)
            d = [d for d in deals if d.position_id == row['position_id']]
            entries = [x for x in d if x.entry == self.sdk.DEAL_ENTRY_IN and x.magic == self.config.magic and x.comment == row['request']['comment']]
            exits = [x for x in d if x.entry in (self.sdk.DEAL_ENTRY_OUT,getattr(self.sdk,'DEAL_ENTRY_OUT_BY',3))]
            complete = len(entries) == 1 and number(entries[0].volume) == number(row['request']['volume'])
            if row['state'] == 'CLOSED':
                complete = complete and sum((number(x.volume) for x in exits),Decimal(0)) == number(row['request']['volume'])
            if not complete: history_complete = False
            if row['state'] != 'CLOSED':
                open_cashflow += sum((number(x.profit)+number(x.commission)+number(x.swap)+number(x.fee) for x in d),Decimal(0))
            if row['state'] == 'CLOSED':
                totals.append(sum((number(x.profit)+number(x.commission)+number(x.swap)+number(x.fee) for x in d), Decimal(0)))
        if not history_complete:
            return dict(total_trades=None,win_rate=None,profit_factor=None,closed_pnl=None,
                        maximum_closed_equity_drawdown=None,open_realized_cashflow=None,history_complete=False,
                        drawdown_scope='UNRESOLVED_BROKER_HISTORY')
        profit = sum((v for v in totals if v > 0), Decimal(0)); loss = -sum((v for v in totals if v < 0), Decimal(0))
        equity = peak = Decimal('50'); dd = Decimal(0)
        for value in totals:
            equity += value; peak = max(peak,equity); dd = max(dd,peak-equity)
        return dict(total_trades=len(totals), win_rate=None if not totals else sum(v>0 for v in totals)/len(totals),
                    profit_factor=None if not loss else str(profit/loss), closed_pnl=str(sum(totals,Decimal(0))),
                    maximum_closed_equity_drawdown=str(dd), drawdown_scope='CLOSED_DEAL_EQUITY_ONLY_NOT_INTRATRADE',
                    open_realized_cashflow=str(open_cashflow),history_complete=history_complete)
