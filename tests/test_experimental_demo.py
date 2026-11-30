"""Invented SDK/quotes/accounts only; never imports or connects real MT5."""
import copy
from datetime import datetime, timezone, timedelta
from decimal import Decimal
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as N
import unittest
from unittest.mock import patch

from iat.demo_execution.policy import Blocked
from iat.demo_execution.readiness import fingerprint
from iat.experimental_demo.core import ExperimentConfig, DemoAdapter, Ledger
from iat.experimental_demo.runtime import Runtime
from iat.experimental_demo.dashboard import create_app

NOW=datetime(2026,11,24,12,0,1,tzinfo=timezone.utc)


class FakeMT5:
    ACCOUNT_TRADE_MODE_DEMO=0
    ACCOUNT_MARGIN_MODE_RETAIL_HEDGING=2
    SYMBOL_TRADE_MODE_FULL=4
    ORDER_TYPE_BUY=0;ORDER_TYPE_SELL=1
    TRADE_ACTION_DEAL=1;ORDER_FILLING_FOK=0;ORDER_TIME_GTC=0
    TRADE_RETCODE_DONE=10009;DEAL_ENTRY_IN=0;DEAL_ENTRY_OUT=1;DEAL_ENTRY_OUT_BY=3
    TIMEFRAME_M1=1;TIMEFRAME_M5=5
    def __init__(self):
        self.account=N(trade_mode=0,login=123,server='invented-server',company='Invented Exness Demo',currency='USD',margin_mode=2,
                       trade_allowed=True,trade_expert=True,balance=50.,equity=50.,margin_free=50.)
        self.terminal=N(connected=True,trade_allowed=True,tradeapi_disabled=False)
        self.spec=N(name='XAUUSD',visible=True,trade_mode=4,trade_tick_size=.01,point=.01,volume_step=.01,
                    volume_min=.01,volume_max=1.,trade_stops_level=1,filling_mode=1)
        self.tick=N(time=int(NOW.timestamp()),time_msc=int(NOW.timestamp()*1000),bid=100.,ask=100.01)
        self.positions=[];self.orders=[];self.deals=[];self.sent=[];self.calls=[]
        self.check_code=0;self.mode='fill';self.margin=1.;self.after_check=None;self.after_send=None
        self.profit_none=False
    def account_info(self): return copy.copy(self.account)
    def terminal_info(self): return copy.copy(self.terminal)
    def symbol_info(self,symbol): return copy.copy(self.spec)
    def symbol_info_tick(self,symbol): return copy.copy(self.tick)
    def positions_get(self,**kw): return tuple(p for p in self.positions if not kw or p.ticket==kw.get('ticket'))
    def orders_get(self): return tuple(self.orders)
    def order_calc_profit(self,side,symbol,volume,price,sl): return None if self.profit_none else -abs(price-sl)*100*volume
    def order_calc_margin(self,*a): return self.margin
    def history_deals_get(self,*a): return tuple(self.deals)
    def order_check(self,r):
        self.calls.append('check')
        if self.after_check:self.after_check()
        return N(retcode=self.check_code)
    def order_send(self,r):
        self.sent.append(copy.deepcopy(r))
        if self.mode=='exception':raise OSError('Invented ambiguous IPC')
        if self.mode=='reject':return N(retcode=10019,order=0,deal=0)
        if 'position' in r:
            p=self.positions.pop()
            self.deals.append(N(symbol='XAUUSD',magic=p.magic,comment=r['comment'],entry=1,position_id=p.identifier,volume=p.volume,profit=.2,commission=0.,swap=0.,fee=0.))
        else:
            p=N(ticket=111,identifier=222,symbol='XAUUSD',magic=r['magic'],type=r['type'],volume=r['volume'],
                sl=r['sl'],tp=r['tp'],price_open=r['price'],profit=0.,swap=0.,time=int(NOW.timestamp()))
            self.positions.append(p)
            self.deals.append(N(symbol='XAUUSD',magic=p.magic,comment=r['comment'],entry=0,position_id=p.identifier,volume=p.volume,profit=0.,commission=0.,swap=0.,fee=0.))
        if self.after_send:self.after_send()
        return N(retcode=10009,order=111,deal=333)


class DemoTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.sdk=FakeMT5()
        self.config=ExperimentConfig(1,fingerprint(123,'invented-server','Invented Exness Demo'),'5',2,'0')
        self.ledger=Ledger(Path(self.tmp.name)/'state',self.config)
        self.a=DemoAdapter(self.sdk,self.config,self.ledger,clock=lambda:NOW,armed=True)
        self.a.command('START')
    def tearDown(self):self.ledger.close();self.tmp.cleanup()
    def plan(self):
        token=object();self.a.plan=token
        return dict(_producer=token,at=NOW.isoformat(),setup_id='INVENTED_SETUP',side='BUY',sl='99.90',tp='100.20',
                    zone={'lower':99.91,'upper':99.95},supporting_evidence=['INVENTED'],contradictory_evidence=[])
    def blocked(self,code,fn):
        with self.assertRaisesRegex(Blocked,code):fn()
    def test_fresh_quote_and_broker_sizing(self):
        key,r=self.a.prepare(self.plan())
        self.assertEqual(len(key),64);self.assertEqual(r['volume'],.03)
        self.assertLessEqual(Decimal(str(r['volume']))*Decimal('13'),Decimal('.5'))
    def test_real_contest_unknown_rejected(self):
        for mode in (1,2,3,None,False):
            self.sdk.account.trade_mode=mode
            self.blocked('DEMO_ACCOUNT_REQUIRED',self.a.guard)
        self.assertEqual(self.sdk.sent,[])
    def test_account_and_server_switch(self):
        self.sdk.account.login=321
        self.blocked('ACCOUNT_IDENTITY_MISMATCH',self.a.guard)
        self.sdk.account.login=123;self.sdk.account.server='other'
        self.blocked('ACCOUNT_IDENTITY_MISMATCH',self.a.guard)
    def test_switch_after_check_never_submits(self):
        self.sdk.after_check=lambda:setattr(self.sdk.account,'login',321)
        self.assertFalse(self.a.submit(self.plan()));self.assertEqual(self.sdk.sent,[])
    def test_switch_during_send_is_uncertain_never_retried(self):
        self.sdk.after_send=lambda:setattr(self.sdk.account,'login',321)
        self.assertFalse(self.a.submit(self.plan()));self.assertEqual(len(self.sdk.sent),1)
        self.assertEqual(self.ledger.rows()[0]['state'],'SUBMITTING')
        self.sdk.account.login=123;self.sdk.after_send=None
        self.a.reconcile();self.assertEqual(self.ledger.rows()[0]['state'],'OPEN')
        self.a.entries=True;self.assertFalse(self.a.submit(self.plan()));self.assertEqual(len(self.sdk.sent),1)
    def test_future_and_stale_quotes(self):
        for delta in (-1,2001,5000):
            self.sdk.tick.time_msc=int(NOW.timestamp()*1000)-delta;self.sdk.tick.time=self.sdk.tick.time_msc//1000
            self.blocked('QUOTE_STALE_OR_FUTURE',self.a.quote)
        self.sdk.tick.time_msc=int(NOW.timestamp()*1000)-2000;self.sdk.tick.time=self.sdk.tick.time_msc//1000
        self.a.quote()
    def test_tick_repeats_do_not_refresh_age(self):
        self.a.quote();self.a.clock=lambda:NOW+timedelta(seconds=3)
        self.blocked('QUOTE_STALE_OR_FUTURE',self.a.quote)
    def test_clock_backwards(self):
        self.a.quote();self.sdk.tick.time_msc-=1;self.sdk.tick.time=self.sdk.tick.time_msc//1000
        self.blocked('QUOTE_CLOCK_BACKWARD',self.a.quote)
    def test_invalid_quote_and_ambiguous_epoch(self):
        self.sdk.tick.ask=99
        self.blocked('QUOTE_PRICE_INVALID',self.a.quote)
        self.sdk.tick.ask=100.01;self.sdk.tick.time+=1
        self.blocked('QUOTE_TIMESTAMP_INVALID',self.a.quote)
    def test_minimum_lot_risk_rejection(self):
        p=self.plan();p['sl']='90'
        self.blocked('MINIMUM_LOT_EXCEEDS_RISK',lambda:self.a.prepare(p))
    def test_free_margin_and_profit_calc(self):
        self.sdk.margin=100
        self.blocked('INSUFFICIENT_MARGIN',lambda:self.a.prepare(self.plan()))
        self.sdk.margin=1;self.sdk.profit_none=True
        self.blocked('STOP_LOSS_CALCULATION_UNAVAILABLE',lambda:self.a.prepare(self.plan()))
    def test_invalid_stop_and_price_grid(self):
        p=self.plan();p['sl']='101'
        self.blocked('INVALID_STOPS',lambda:self.a.prepare(p))
        p['sl']='99.901';self.blocked('STRUCTURAL_LEVEL_NOT_ON_TICK_GRID',lambda:self.a.prepare(p))
    def test_spread_and_close_only(self):
        self.sdk.tick.ask=100.10
        self.blocked('SPREAD_LIMIT',lambda:self.a.prepare(self.plan()))
        self.sdk.tick.ask=100.01;self.sdk.spec.trade_mode=3
        self.blocked('NEW_POSITION_NOT_PERMITTED',lambda:self.a.prepare(self.plan()))
    def test_manual_position_and_orders_not_managed(self):
        self.sdk.positions=[N(symbol='XAUUSD',magic=1,ticket=999)]
        self.blocked('SYMBOL_POSITION_OR_ORDER_EXISTS',lambda:self.a.prepare(self.plan()))
        self.a.close_position('OPERATOR_CLOSE');self.assertEqual(self.sdk.sent,[])
        self.sdk.positions=[];self.sdk.orders=[N(symbol='XAUUSD',magic=1)]
        self.blocked('SYMBOL_POSITION_OR_ORDER_EXISTS',lambda:self.a.prepare(self.plan()))
    def test_nonhedging_rejected(self):
        self.sdk.account.margin_mode=0
        self.blocked('DEDICATED_HEDGING_DEMO_REQUIRED',self.a.guard)
    def test_disabled_and_permissions(self):
        self.a.armed=False;self.blocked('EXPLICIT_OPERATOR_ACTIVATION_REQUIRED',lambda:self.a.prepare(self.plan()))
        self.a.armed=True;self.sdk.terminal.tradeapi_disabled=True
        self.blocked('TRADING_PERMISSIONS_DISABLED',lambda:self.a.prepare(self.plan()))
    def test_disconnect_no_send(self):
        self.sdk.terminal.connected=False
        self.assertFalse(self.a.submit(self.plan()));self.assertEqual(self.sdk.sent,[])
    def test_valid_fill_stop_and_durable_duplicate(self):
        self.assertTrue(self.a.submit(self.plan()));self.assertEqual(self.ledger.rows()[0]['state'],'OPEN')
        self.a.close_position('INVENTED_STRUCTURAL_INVALIDATION');self.assertEqual(self.ledger.rows()[0]['state'],'CLOSED')
        self.a.entries=True;self.assertFalse(self.a.submit(self.plan()));self.assertEqual(len(self.sdk.sent),2)
        self.assertEqual(self.a.metrics()['total_trades'],1)
    def test_rejected_check_no_send(self):
        self.sdk.check_code=10019
        self.assertFalse(self.a.submit(self.plan()));self.assertEqual(self.sdk.sent,[])
    def test_rejected_order_never_retry(self):
        self.sdk.mode='reject';p=self.plan()
        self.assertFalse(self.a.submit(p));self.a.entries=True;self.assertFalse(self.a.submit(p));self.assertEqual(len(self.sdk.sent),1)
    def test_ambiguous_send_and_restart_default_pause(self):
        self.sdk.mode='exception';self.assertFalse(self.a.submit(self.plan()))
        a=DemoAdapter(self.sdk,self.config,self.ledger,clock=lambda:NOW,armed=True)
        self.assertFalse(a.entries);self.blocked('SUBMISSION_UNCERTAIN_NO_RETRY',a.reconcile)
        self.assertEqual(len(self.sdk.sent),1)
    def test_stop_discrepancy_latches(self):
        self.sdk.after_send=lambda:setattr(self.sdk.positions[0],'sl',0.)
        self.assertFalse(self.a.submit(self.plan()));self.assertFalse(self.a.entries)
        self.assertEqual(self.ledger.rows()[0]['state'],'PROTECTION_UNVERIFIED')
    def test_partial_fill_latches(self):
        self.sdk.after_send=lambda:setattr(self.sdk.positions[0],'volume',.01)
        self.assertFalse(self.a.submit(self.plan()));self.assertFalse(self.a.entries)
    def test_close_uncertainty_never_resubmits(self):
        self.assertTrue(self.a.submit(self.plan()));self.sdk.mode='exception'
        with self.assertRaises(OSError):self.a.close_position('OPERATOR_CLOSE')
        self.blocked('CLOSE_UNCERTAIN_NO_RETRY',lambda:self.a.close_position('OPERATOR_CLOSE'))
        self.assertEqual(len(self.sdk.sent),2)
    def test_pause_retains_close_and_emergency_persistent(self):
        self.assertTrue(self.a.submit(self.plan()));self.a.command('PAUSE')
        self.assertFalse(self.a.entries);self.a.command('EMERGENCY')
        self.assertEqual(self.ledger.rows()[0]['state'],'CLOSED')
        other=DemoAdapter(self.sdk,self.config,self.ledger,clock=lambda:NOW,armed=True)
        self.assertTrue(other.emergency);self.blocked('EMERGENCY_LATCHED',lambda:other.command('START'))
    def test_process_lease_and_corruption(self):
        self.blocked('EXPERIMENT_ALREADY_RUNNING',lambda:Ledger(self.ledger.root,self.config))
        with self.ledger.db() as db:db.execute("UPDATE events SET sha='bad' WHERE seq=1")
        self.blocked('LEDGER_CORRUPT',self.ledger.rows)
    def test_ledger_projection_tampering(self):
        self.a.submit(self.plan())
        with self.ledger.db() as db:db.execute("UPDATE intents SET state='CLOSED'")
        self.blocked('LEDGER_CORRUPT',self.ledger.rows)
    def test_missing_calendar_stays_wait_and_no_orders(self):
        runtime=Runtime(self.a)
        with patch.object(runtime.strategy,'update',side_effect=Blocked('EXPERIMENT_SESSION_ASSURANCE_UNAVAILABLE')):
            r=runtime.tick()
        self.assertEqual(r['signal'],'WAIT');self.assertFalse(r['execution_allowed'])
        self.assertEqual(r['exness_calendar'],'BLOCKED');self.assertEqual(self.sdk.sent,[])
    def test_untrusted_plan(self):
        p=self.plan();p['_producer']=object()
        self.blocked('TRUSTED_STRATEGY_PLAN_REQUIRED',lambda:self.a.prepare(p))
    def test_http_controls_require_origin_token_and_are_queued(self):
        runtime=Runtime(self.a);app=create_app(runtime,'a'*64);client=app.test_client()
        self.assertEqual(client.post('/control',json={'command':'START'},base_url='http://127.0.0.1').status_code,403)
        headers={'X-IAT-Control':'a'*64,'Origin':'http://127.0.0.1'}
        self.assertEqual(client.post('/control',json={'command':'PAUSE'},headers=headers,base_url='http://127.0.0.1').status_code,202)
        self.assertEqual(client.get('/snapshot',base_url='http://evil.test').status_code,403)
        self.assertEqual(self.sdk.sent,[])

    def test_stop_discrepancy_emergency_closes_only_known_position(self):
        self.sdk.after_send=lambda:setattr(self.sdk.positions[0],'sl',0.)
        self.assertFalse(self.a.submit(self.plan()))
        self.sdk.after_send=None
        self.a.command('EMERGENCY')
        self.assertEqual(len(self.sdk.sent),2)
        self.assertEqual(self.ledger.rows()[0]['state'],'CLOSED')
    def test_adverse_fill_slippage_blocks(self):
        self.sdk.after_send=lambda:setattr(self.sdk.positions[0],'price_open',100.50)
        self.assertFalse(self.a.submit(self.plan()));self.assertFalse(self.a.entries)
        self.assertEqual(self.ledger.rows()[0]['state'],'PROTECTION_UNVERIFIED')
    def test_cost_reserve_explicit_and_budget_enforced(self):
        self.blocked('NUMERIC_INVALID',lambda:ExperimentConfig(1,self.config.expected_account_fingerprint,'5',2,'NaN'))
        self.sdk.account.equity=.1
        self.blocked('MINIMUM_LOT_EXCEEDS_RISK',lambda:self.a.prepare(self.plan()))
    def test_uncertain_history_does_not_become_zero_pnl(self):
        self.assertTrue(self.a.submit(self.plan()))
        self.a.close_position('OPERATOR_CLOSE')
        self.sdk.deals=[]
        self.assertFalse(self.a.metrics()['history_complete'])
        self.a.entries=True
        self.blocked('DEAL_HISTORY_UNAVAILABLE',lambda:self.a.prepare(self.plan()))
    def test_ledger_config_cannot_change_baseline(self):
        self.blocked('FROZEN_EXPERIMENT_RISK',lambda:ExperimentConfig(1,self.config.expected_account_fingerprint,'5',2,'0',starting_capital='500'))
    def test_sell_uses_bid_entry_and_ask_close(self):
        p=self.plan();p.update(side='SELL',sl='100.10',tp='99.80')
        self.assertTrue(self.a.submit(p));self.assertEqual(self.sdk.sent[0]['price'],100.)
        self.a.close_position('OPERATOR_CLOSE');self.assertEqual(self.sdk.sent[1]['price'],100.01)
    def test_structural_age_limit_not_timer_exit(self):
        p=self.plan();p['at']=(NOW-timedelta(seconds=30.001)).isoformat()
        self.blocked('STRUCTURAL_ANALYSIS_STALE',lambda:self.a.prepare(p))
        self.assertEqual(self.sdk.sent,[])
    def test_changing_quote_after_order_check_requires_new_qualification(self):
        self.sdk.after_check=lambda:setattr(self.sdk.tick,'ask',100.02)
        self.assertFalse(self.a.submit(self.plan()));self.assertEqual(self.sdk.sent,[])
    def test_wrong_owner_thread_refused(self):
        self.a.owner=-1;self.blocked('SDK_OWNER_MISMATCH',self.a.guard)
    def test_real_live_projection_reuses_original_evaluator_with_invented_bars(self):
        from iat.experimental_demo.strategy import LiveStrategy
        class InventedCalendar:
            version=2;symbol='XAUUSD'
            def validate_history(self,*args,**kwargs):pass
            def expected_opens(self,*args):return iter(())
            def public_state(self,at):return dict(verification='VERIFIED_DECLARATIONS',permissions=dict(broker_permissions_verified=True,phase='FULL_TRADING'))
        arrays={}
        for tf,seconds in ((1,60),(5,300)):
            end=int(NOW.timestamp())//seconds*seconds
            arrays[tf]=[dict(time=end-(300-i)*seconds,open=100.+i%4,high=100.2+i%4,low=99.8+i%4,close=100.+i%4) for i in range(300)]
        self.sdk.copy_rates_from_pos=lambda symbol,tf,pos,count:arrays[tf]
        strategy=LiveStrategy(self.a,InventedCalendar())
        result=strategy.update()
        self.assertIn(result['signal'],('BUY','SELL','WAIT'))
        self.assertEqual(strategy.last_context.provenance,'VALIDATED_LIVE')
        self.assertEqual(strategy.last_context.signal,'WAIT')
        self.assertFalse(strategy.last_context.execution_allowed)
        before=strategy.previous_cutoff
        self.assertEqual(strategy.update(),result);self.assertEqual(before,strategy.previous_cutoff)
        arrays[1][-1]['close']+=.01
        self.blocked('LIVE_CANDLE_REVISION',strategy.update)
    def test_forming_candle_rejected_before_context(self):
        from iat.experimental_demo.strategy import LiveStrategy
        end=int(NOW.timestamp())//60*60
        data=[dict(time=end-(299-i)*60,open=100.,high=101.,low=99.,close=100.) for i in range(300)]
        self.sdk.copy_rates_from_pos=lambda *args:data
        self.blocked('BAR_UNCLOSED',LiveStrategy(self.a).update)

    def test_structural_target_contact_closes_at_fresh_quote_without_timer(self):
        from iat.experimental_demo.strategy import LiveStrategy
        p=self.plan();p['target']={'lower':100.2,'upper':100.3}
        self.assertTrue(self.a.submit(p))
        later=NOW+timedelta(minutes=1)
        self.a.clock=lambda:later
        self.sdk.tick.time=int(later.timestamp());self.sdk.tick.time_msc=int(later.timestamp()*1000)
        strategy=LiveStrategy(self.a)
        strategy.last_context=N(analysis_at=later.isoformat(),evidence=(),observed_facts={'M1':{'data_as_of':later.isoformat()}},
            interpretations={'source_registry':{'INVENTED_CANDLE':dict(kind='CANDLE',timeframe='M1',available_at=later.isoformat(),ohlc=dict(close=100.1,high=100.21,low=100.))}})
        strategy.structural_exit()
        self.assertEqual(len(self.sdk.sent),2);self.assertEqual(self.sdk.sent[-1]['price'],100.)
        self.assertEqual(self.ledger.rows()[0]['state'],'CLOSED')
    def test_original_confirmation_candle_cannot_trigger_pre_entry_exit(self):
        from iat.experimental_demo.strategy import LiveStrategy
        p=self.plan();p['target']={'lower':100.2,'upper':100.3}
        self.assertTrue(self.a.submit(p))
        strategy=LiveStrategy(self.a)
        strategy.last_context=N(analysis_at=NOW.isoformat())
        strategy.structural_exit()
        self.assertEqual(len(self.sdk.sent),1)

    def test_nonempty_truncated_history_cannot_understate_entry_costs(self):
        self.assertTrue(self.a.submit(self.plan()));self.a.close_position('OPERATOR_CLOSE')
        self.sdk.deals=[d for d in self.sdk.deals if d.entry==1]
        metrics=self.a.metrics()
        self.assertFalse(metrics['history_complete']);self.assertIsNone(metrics['closed_pnl'])
    def test_open_charges_are_recorded_in_experimental_equity(self):
        self.assertTrue(self.a.submit(self.plan()))
        self.sdk.deals[0].commission=-.10
        runtime=Runtime(self.a)
        with patch.object(runtime.strategy,'update',side_effect=Blocked('EXPERIMENT_SESSION_ASSURANCE_UNAVAILABLE')):
            r=runtime.tick()
        self.assertEqual(r['open_realized_cashflow'],'-0.1')
        self.assertEqual(Decimal(r['experimental_virtual_equity']),Decimal('49.9'))
        self.assertEqual(Decimal(r['maximum_drawdown']),Decimal('.1'))

    def test_larger_demo_balance_cannot_supply_margin_outside_usd50_allocation(self):
        self.sdk.account.balance=10000.;self.sdk.account.equity=10000.;self.sdk.account.margin_free=10000.
        self.sdk.margin=50.01
        self.blocked('INSUFFICIENT_MARGIN',lambda:self.a.prepare(self.plan()))
        self.assertEqual(self.sdk.sent,[])
        self.sdk.margin=49.
        self.a.prepare(self.plan())
        original=self.ledger.reserve
        def changed_margin(*args):
            original(*args);self.sdk.margin=50.01
        with patch.object(self.ledger,'reserve',side_effect=changed_margin):
            self.assertFalse(self.a.submit(self.plan()))
        self.assertEqual(self.sdk.sent,[])

    def test_durable_intent_delay_cannot_send_a_stale_quote(self):
        original=self.ledger.reserve
        def delayed(*args):
            original(*args)
            self.a.clock=lambda:NOW+timedelta(seconds=3)
        with patch.object(self.ledger,'reserve',side_effect=delayed):
            self.assertFalse(self.a.submit(self.plan()))
        self.assertEqual(self.sdk.sent,[]);self.assertFalse(self.a.entries)
        self.assertEqual(self.ledger.rows()[0]['state'],'SUBMITTING')
    def test_durable_intent_delay_cannot_send_stale_analysis_with_fresh_quote(self):
        original=self.ledger.reserve
        def delayed(*args):
            original(*args)
            later=NOW+timedelta(seconds=31)
            self.a.clock=lambda:later
            self.sdk.tick.time=int(later.timestamp());self.sdk.tick.time_msc=int(later.timestamp()*1000)
        with patch.object(self.ledger,'reserve',side_effect=delayed):
            self.assertFalse(self.a.submit(self.plan()))
        self.assertEqual(self.sdk.sent,[]);self.assertFalse(self.a.entries)

    def test_dashboard_risk_rejection_is_wait_not_execution_permission(self):
        runtime=Runtime(self.a);p=self.plan();self.sdk.margin=100.
        market=dict(signal='BUY',reason_codes=['INVENTED_QUALIFIED_CANDIDATE'],plan=p)
        with patch.object(runtime.strategy,'update',return_value=market),patch.object(runtime.strategy,'structural_exit'):
            r=runtime.tick()
        self.assertEqual(r['entry_signal'],'BUY');self.assertEqual(r['signal'],'WAIT')
        self.assertFalse(r['execution_allowed']);self.assertIn('INSUFFICIENT_MARGIN',r['reason_codes'])
        self.assertEqual(r['entry_attempt_outcome'],'REJECTED_OR_UNRESOLVED');self.assertEqual(self.sdk.sent,[])

    def test_unchanged_original_sr_reports_both_directions(self):
        # Digests measured from exact parent 224acdb using the original evaluator,
        # before extracting the shared predicates. No existing golden was changed.
        from entry_fixtures import snapshot
        from iat.intelligence.sr_rejection import evaluate_sr_rejection
        for mirror, expected in ((False,'472bf20e7fae47d3ea5ea6f796f395dbe1d047835d4a8d94eef93830aa6f941a'),
                                 (True,'7d082ba153b27aab1e7096753974d6016734eb890b3b80b2ab319d96498a8bb5')):
            v,c,i=snapshot(mirror=mirror)
            self.assertEqual(evaluate_sr_rejection(v,c,view_inputs=i)['sha256'],expected)

    def test_validate_only_without_sdk_or_state(self):
        spec=importlib.util.spec_from_file_location('experimental_cli',Path(__file__).resolve().parents[1]/'diagnostics/run_experimental_demo.py')
        cli=importlib.util.module_from_spec(spec);spec.loader.exec_module(cli)
        path=Path(self.tmp.name)/'config.json';path.write_text(json.dumps(__import__('dataclasses').asdict(self.config)))
        with patch.dict(sys.modules,{'MetaTrader5':None}):
            self.assertEqual(cli.main(['--validate-only','--config',str(path)]),0)
            self.assertEqual(cli.main(['--validate-only','--activate-demo','--config',str(path)]),2)


if __name__=='__main__':unittest.main()
