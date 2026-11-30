"""Offline invented journal fixtures only; no operator archives or MT5 attachment."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from contextlib import redirect_stdout, closing
from io import StringIO
import json
import sqlite3
import tracemalloc
import unittest

from iat.journal_audit import audit_sources, fingerprint, AuditError
from iat.intelligence.strategy_replay import digest
from iat.e5_protocol import protocol
from iat.live_observer import ShadowLog, base
from iat.live_ai_runtime import AIJournal
from iat.live_shadow.store import Journal
from test_live_shadow import cfg, raw_packet
from diagnostics.audit_e5_journals import main

NOW = datetime(2026,11,24,7,20,2,tzinfo=timezone.utc)
SECRET = 'PRIVATE_ACCOUNT_SERVER_PASSWORD_TOKEN_NEVER_PUBLISH'


def seal(value, field='sha256'):
    return dict(value, **{field:digest({k:v for k,v in value.items() if k != field})})


def quote(ask=True, at=NOW):
    q = dict(observed_at_utc=at.isoformat(), epoch_milliseconds=int(at.timestamp()*1000),
             epoch_seconds=int(at.timestamp()), bid=100.0, price_basis='OBSERVED_MT5_BID')
    if ask:
        q['ask'] = 100.1
    return q


def raw_bars(change=False):
    t=NOW.replace(second=0)-timedelta(minutes=5)
    return {tf:dict(position=1,requested_count=3,rates=[dict(time=int((t+timedelta(minutes=period*i)).timestamp()),
                open=100.0,high=102.0 if change else 101.0,low=99.0,close=100.0,
                tick_volume=10,spread=20,real_volume=0) for i in range(3)]) for tf,period in [('M1',1),('M5',5)]}


def fixture(root, *, ask=True, offsets=(0,10), revised=False):
    log=ShadowLog(Path(root)/'jsonl')
    for i, offset in enumerate(offsets):
        at=NOW+timedelta(seconds=offset)
        r=base(at.isoformat())
        r.update(feed_status='CONNECTED',quote=quote(ask=ask,at=at-timedelta(milliseconds=500)))
        r['private_extra'] = SECRET
        r=seal(r,'snapshot_id')
        log.append(r,raw_bars(change=revised and i>0))
    journal=AIJournal(log.root)
    journal.append(r,dict(claims=dict(bundle_id='b'*64)),dict(text=SECRET))
    return dict(research=log.root/'research.jsonl', raw_candles=log.root/'raw-candles.jsonl',commentary=journal.path)


def sqlite_fixture(root):
    j=Journal(Path(root)/'b2',cfg(),create=True,source_kind='SYNTHETIC_FIXTURE')
    j.record(raw_packet(0))
    j.record(raw_packet(1))
    return j.path


class JournalAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory(prefix='iat invented audit ')
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.inputs=fixture(self.root)

    def run_audit(self, name='out', inputs=None, **kwargs):
        return audit_sources(self.inputs if inputs is None else inputs,self.root/name,authorized_offline_snapshot=True,**kwargs)

    def safe(self, r):
        self.assertEqual(r['sha256'],digest({k:v for k,v in r.items() if k != 'sha256'}))
        self.assertEqual(r['status'],'BLOCKED')
        self.assertEqual(r['qualification'],'DATA_NOT_QUALIFIED')
        self.assertEqual(r['historical_performance'],'UNMEASURED')
        self.assertEqual(r['historical_comparisons'],'NOT_RUN')
        self.assertFalse(r['execution_allowed'])
        self.assertNotIn(SECRET,json.dumps(r))
        self.assertNotIn(str(self.root),json.dumps(r))

    def test_actual_jsonl_producer_contracts_and_unchanged_sources(self):
        before={k:fingerprint(p) for k,p in self.inputs.items()}
        r=self.run_audit(); self.safe(r)
        self.assertEqual(r['audit_status'],'COMPLETE')
        for role in self.inputs:
            s=r['sources'][role]
            self.assertTrue(s['unchanged'])
            self.assertEqual(s['integrity']['status'],'VERIFIED_SCOPED_CHECKSUMS')
            self.assertEqual(before[role],fingerprint(self.inputs[role]))
        self.assertEqual(r['unmatched_raw_source_references'],0)
        stats=r['sources']['research']['statistics']
        self.assertEqual(stats['quote_field_coverage']['valid_bid_ask_pairs'],2)
        self.assertEqual(stats['acquisition_delay_ms']['min_ms'],500)
        self.assertEqual(stats['quote_field_coverage']['explicit_sequence_fields'],0)
        self.assertEqual(stats['quote_field_coverage']['explicit_quote_availability_fields'],0)
        self.assertEqual(stats['acquisition_delay_ms']['count'],2)
        self.assertIn('NATIVE_RECEIPT_HISTORY_OR_REVIEWED_AVAILABILITY_CONTRACT_UNAVAILABLE',r['e5_blockers'])

    def test_bid_only_sample_does_not_invent_ask_or_sequence(self):
        inputs=fixture(self.root/'bid-only',ask=False)
        r=self.run_audit(inputs=inputs)
        q=r['sources']['research']['statistics']['quote_field_coverage']
        self.assertEqual(q['bid_field_present'],2)
        self.assertEqual(q['ask_field_present'],0)
        self.assertEqual(q['valid_bid_ask_pairs'],0)
        self.safe(r)

    def test_partial_ask_coverage_is_counted_without_generalizing_sample(self):
        p=self.inputs['research']; rows=[json.loads(line) for line in p.read_text().splitlines()]
        rows[0]['report']['quote'].pop('ask')
        rows[0]['report']=seal(rows[0]['report'],'snapshot_id')
        rows[0]=seal(rows[0]);rows[1]['previous_entry_sha256']=rows[0]['sha256'];rows[1]=seal(rows[1])
        p.write_text(''.join(json.dumps(v)+'\n' for v in rows))
        r=self.run_audit();q=r['sources']['research']['statistics']['quote_field_coverage']
        self.assertEqual(q['ask_field_present'],1)
        self.assertEqual(q['quote_observations'],2)

    def test_malformed_truncated_duplicate_keys_and_oversized_jsonl(self):
        p=self.inputs['research']
        p.write_bytes(p.read_bytes()+b'{"x":1,"x":2}\n'+b'not JSON\n'+b'{"incomplete":')
        r=self.run_audit()
        c=r['sources']['research']['statistics']['counts']
        self.assertEqual(c['malformed_records'],3)
        self.assertEqual(c['unterminated_records'],1)
        self.assertEqual(r['sources']['research']['integrity']['status'],'NOT_ESTABLISHED')
        self.safe(r)
        long=self.root/'long.jsonl';long.write_bytes(b'x'*200000+b'\n'+self.inputs['raw_candles'].read_bytes())
        r=self.run_audit('long',inputs=dict(raw_candles=long),max_line=2048)
        self.assertEqual(r['sources']['raw_candles']['statistics']['counts']['oversized_records'],1)
        self.assertEqual(r['sources']['raw_candles']['statistics']['counts']['recognized_records'],1)

    def test_hash_chain_corruption_and_missing_prefix_fail_closed(self):
        p=self.inputs['research'];original=p.read_bytes()
        rows=[json.loads(line) for line in p.read_text().splitlines()]
        rows[1]['previous_entry_sha256']='e'*64
        p.write_text(''.join(json.dumps(seal(v))+'\n' for v in rows))
        r=self.run_audit('link')
        self.assertIn('JOURNAL_CHAIN_LINK_OR_PREFIX_MISMATCH',r['sources']['research']['reason_codes'])
        p.write_bytes(original.splitlines(keepends=True)[1])
        r=self.run_audit('prefix')
        self.assertEqual(r['sources']['research']['integrity']['status'],'NOT_ESTABLISHED')
        self.safe(r)

    def test_rechecksummed_research_record_cannot_claim_execution_authorization(self):
        p=self.inputs['research'];rows=[json.loads(line) for line in p.read_text().splitlines()]
        rows[0]['report']['execution_allowed']=True
        rows[0]['report']=seal(rows[0]['report'],'snapshot_id');rows[0]=seal(rows[0])
        rows[1]['previous_entry_sha256']=rows[0]['sha256'];rows[1]=seal(rows[1])
        p.write_text(''.join(json.dumps(v)+'\n' for v in rows))
        r=self.run_audit()
        self.assertIn('JOURNAL_SAFETY_CONFLICT',r['sources']['research']['reason_codes'])
        self.assertEqual(r['sources']['research']['integrity']['status'],'NOT_ESTABLISHED')
        self.safe(r)

    def test_record_payload_snapshot_and_raw_source_hash_corruption(self):
        p=self.inputs['research'];rows=[json.loads(line) for line in p.read_text().splitlines()]
        rows[0]['report']['quote']['bid']=99
        p.write_text(''.join(json.dumps(v)+'\n' for v in rows))
        raw=self.inputs['raw_candles'];v=json.loads(raw.read_text());v['raw']['M1']['rates'][0]['close']=99;raw.write_text(json.dumps(v)+'\n')
        r=self.run_audit()
        self.assertIn('JOURNAL_RECORD_CHECKSUM_MISMATCH',r['sources']['research']['reason_codes'])
        self.assertIn('RAW_SOURCE_CHECKSUM_MISMATCH',r['sources']['raw_candles']['reason_codes'])
        self.assertGreater(r['unmatched_raw_source_references'],0)

    def test_missing_unexpected_fields_and_schema_versions_remain_unsupported(self):
        p=self.inputs['commentary']; v=json.loads(p.read_text());v[SECRET]=SECRET;v=seal(v);p.write_text(json.dumps(v)+'\n')
        r=self.run_audit('extra')
        self.assertIn('JOURNAL_FIELDS_UNSUPPORTED',r['sources']['commentary']['reason_codes']);self.safe(r)
        v.pop(SECRET);v['commentary_log_version']=42;v=seal(v);p.write_text(json.dumps(v)+'\n')
        r=self.run_audit('version')
        self.assertIn('JOURNAL_SCHEMA_VERSION_UNSUPPORTED',r['sources']['commentary']['reason_codes'])
        self.assertFalse(r['sources']['commentary']['all_records_recognized'])

    def test_duplicate_backwards_and_gap_observations_are_not_native_missing_ticks(self):
        inputs=fixture(self.root/'clock',offsets=(0,0,-1,100))
        r=self.run_audit(inputs=inputs)
        s=r['sources']['research']['statistics']
        self.assertGreater(s['counts']['duplicate_observation_records'],0)
        self.assertGreater(s['issues']['OBSERVATION_CLOCK_BACKWARD'],0)
        self.assertGreater(s['counts']['nominal_observation_gaps'],0)
        self.assertIn('NOT_VERIFIED_MISSING_TICKS',s['gap_semantics'])

    def test_candle_coverage_revisions_and_no_invented_finality(self):
        inputs=fixture(self.root/'revisions',revised=True)
        r=self.run_audit(inputs=inputs)
        s=r['sources']['raw_candles']['statistics']
        self.assertGreater(s['frames']['M1']['changed_ohlc_at_same_opening'],0)
        self.assertEqual(s['frames']['M1'].get('explicit_availability_fields',0),0)
        self.assertEqual(s['frames']['M5'].get('declared_finality_fields',0),0)
        self.assertIn('UNESTABLISHED',s['finality'])

    def test_candle_nominal_gaps_duplicates_and_order_do_not_approve_sessions(self):
        p=self.inputs['raw_candles'];r=json.loads(p.read_text())
        rates=r['raw']['M1']['rates'];rates[1]['time']=rates[2]['time'];rates[2]['time']=rates[0]['time']
        r['source_id']=digest(r['raw']);p.write_text(json.dumps(r)+'\n')
        r=self.run_audit(inputs=dict(raw_candles=p));s=r['sources']['raw_candles']
        self.assertEqual(s['statistics']['frames']['M1']['nominal_intrabatch_gaps'],1)
        self.assertEqual(s['statistics']['frames']['M1']['nominal_missing_grid_slots'],1)
        self.assertIn('DUPLICATE_CANDLE_WITHIN_BATCH',s['reason_codes'])
        self.assertIn('CANDLE_BATCH_OUT_OF_ORDER',s['reason_codes'])
        self.assertEqual(r['exness'],'BLOCKED');self.safe(r)

    def test_source_date_mismatch_and_source_reference_mismatch(self):
        self.inputs['raw_candles'].write_bytes(b'')
        r=self.run_audit(start='2026-11-11T00:00:00Z',end='2026-11-13T22:00:00Z')
        self.assertIn('SOURCE_DATE_SCOPE_MISMATCH',r['sources']['research']['reason_codes'])
        self.assertGreater(r['unmatched_raw_source_references'],0)
        self.assertEqual(r['sources']['research']['statistics']['counts']['timestamps_outside_requested_window'],4)

    def test_snapshot_permission_missing_input_and_source_changes_fail_closed(self):
        r=audit_sources(self.inputs,self.root/'no-auth')
        self.assertEqual(r['audit_status'],'INCOMPLETE')
        self.assertIn('AUTHORIZED_CONSISTENT_OFFLINE_SNAPSHOT_REQUIRED',r['sources']['research']['reason_codes'])
        r=self.run_audit('missing',inputs=dict(research=self.root/'not-present'))
        self.assertEqual(r['audit_status'],'INCOMPLETE');self.safe(r)
        original=fingerprint
        def changed(path):
            if path == self.inputs['research']:
                path.write_bytes(path.read_bytes()+b'\n')
            return original(path)
        with patch('iat.journal_audit.fingerprint',side_effect=changed):
            r=self.run_audit('changed')
        self.assertFalse(r['sources']['research']['unchanged'])
        self.assertEqual(r['sources']['research']['integrity']['status'],'NOT_ESTABLISHED')

    def test_new_output_atomic_failure_and_private_paths(self):
        self.run_audit()
        original=(self.root/'out/journal-audit.json').read_bytes()
        with self.assertRaises(AuditError):self.run_audit()
        self.assertEqual(original,(self.root/'out/journal-audit.json').read_bytes())
        with patch('iat.evidence.AtomicEvidence.publish',side_effect=OSError(SECRET)):
            with self.assertRaises(OSError):self.run_audit('failed')
        failed=json.loads((self.root/'failed/journal-audit.json').read_text())
        self.assertEqual(failed['status'],'FAIL')
        self.assertEqual(failed['reason_codes'],['RUN_INCOMPLETE'])
        with self.assertRaises(ValueError):audit_sources(self.inputs,Path(__file__).parent/'must-not-exist')
        self.assertFalse((Path(__file__).parent/'must-not-exist').exists())

    def test_memory_is_bounded_for_large_repeated_raw_records(self):
        line=self.inputs['raw_candles'].read_bytes()
        # Stream-generated >10MiB file, not a claim to reproduce the 1.73GB archive.
        p=self.root/'large.jsonl'
        with p.open('wb') as f:
            for _ in range(12000):f.write(line)
        self.assertGreater(p.stat().st_size,10*1024*1024)
        tracemalloc.start()
        try:
            r=self.run_audit('large',inputs=dict(raw_candles=p),max_line=8192)
            _,peak=tracemalloc.get_traced_memory()
        finally:tracemalloc.stop()
        self.assertLess(peak,8*1024*1024)
        self.assertEqual(r['sources']['raw_candles']['statistics']['counts']['recognized_records'],12000)
        self.assertTrue(r['sources']['raw_candles']['unchanged'])
        self.assertFalse(list((self.root/'large').glob('.iat-audit-index-*')))

    def test_record_and_disk_index_limits_do_not_claim_complete_scan(self):
        r=self.run_audit('limit',max_records=1)
        self.assertEqual(r['audit_status'],'INCOMPLETE')
        r=self.run_audit('index-limit',max_index=1)
        self.assertEqual(r['audit_status'],'INCOMPLETE')
        self.safe(r)

    def test_consolidated_command_binds_audit_and_exact_boundary_without_qualifying(self):
        from test_boundary_reproduction import fixture as boundary_fixture
        boundary=boundary_fixture(self.root/'boundary-inputs')
        args=['--authorized-offline-snapshot','--output-directory',str(self.root/'combined')]
        for role,path in self.inputs.items():args+=['--'+role.replace('_','-'),str(path)]
        for role,path in zip(('m1','m5','original-report','calendar'),boundary):args+=['--boundary-'+role,str(path)]
        with redirect_stdout(StringIO()):code=main(args)
        self.assertEqual(code,3)
        r=json.loads((self.root/'combined/evidence-readiness.json').read_text())
        self.assertEqual(r['boundary_reproduction']['window_source'],'ORIGINAL_REPORT')
        self.assertEqual(r['boundary_operation'],'COMPLETED_RESEARCH')
        self.assertEqual(r['status'],'BLOCKED')
        self.assertEqual(r['e5_admission'],'NOT_RUN')
        self.assertNotIn(SECRET,json.dumps(r))
        summary=(self.root/'combined/evidence-readiness.txt').read_text()
        self.assertNotIn(SECRET,summary)
        self.assertIn('UNMEASURED',summary)

    def test_future_quote_and_conflicting_epochs_are_reported_not_repaired(self):
        p=self.inputs['research'];rows=[json.loads(line) for line in p.read_text().splitlines()]
        rows[0]['report']['quote']=quote(at=NOW+timedelta(seconds=1))
        rows[0]['report']['quote']['epoch_seconds']+=10
        rows[0]['report']=seal(rows[0]['report'],'snapshot_id');rows[0]=seal(rows[0])
        rows[1]['previous_entry_sha256']=rows[0]['sha256'];rows[1]=seal(rows[1])
        p.write_text(''.join(json.dumps(v)+'\n' for v in rows))
        r=self.run_audit();codes=r['sources']['research']['reason_codes']
        self.assertIn('QUOTE_EPOCH_TIMESTAMP_CONFLICT',codes)
        self.assertIn('QUOTE_FUTURE_RELATIVE_TO_ACQUISITION',codes)
        self.safe(r)

    def test_recorded_connection_generation_and_disconnect_fields_are_counted(self):
        p=self.inputs['research'];rows=[json.loads(line) for line in p.read_text().splitlines()]
        for i,r in enumerate(rows):
            r['report']['connection']=dict(connected=(i==0),connection_generation=i)
            r['report']=seal(r['report'],'snapshot_id')
            if i:r['previous_entry_sha256']=rows[i-1]['sha256']
            rows[i]=seal(r)
        p.write_text(''.join(json.dumps(v)+'\n' for v in rows))
        r=self.run_audit();c=r['sources']['research']['statistics']['counts']
        self.assertEqual(c['explicit_disconnected_observations'],1)
        self.assertEqual(c['observed_connection_generation_changes'],1)
        self.safe(r)

    def test_culture_formatted_utc_arguments_are_rejected_without_implicit_conversion(self):
        out=self.root/'culture-window'
        args=['--research',str(self.inputs['research']),'--authorized-offline-snapshot',
              '--output-directory',str(out),'--start-utc','11/12/2026 21:50:00','--end-utc','11/12/2026 23:10:00']
        messages=StringIO()
        with redirect_stdout(messages):code=main(args)
        self.assertEqual(code,2)
        self.assertIn('AUDIT_UTC_WINDOW_INVALID_OR_AMBIGUOUS',messages.getvalue())
        self.assertFalse(out.exists())
        self.assertNotIn('11/12/2026',messages.getvalue())

    def test_existing_frozen_usd50_protocol_is_unchanged(self):
        self.assertEqual(protocol()['sha256'],'e31b4c038dccdee4426cbdef879ef0ea23f2a8afd57b8d4309042194da4c01c8')
        self.assertEqual(protocol()['policies']['starting_capital'],'50')

    def test_cli_missing_sources_reports_without_private_error_text(self):
        output=StringIO()
        with redirect_stdout(output):
            code=main(['--research',str(self.root/SECRET),'--output-directory',str(self.root/'cli'),'--authorized-offline-snapshot'])
        self.assertEqual(code,2)
        self.assertNotIn(SECRET,output.getvalue())
        self.assertEqual(json.loads((self.root/'cli/journal-audit.json').read_text())['status'],'BLOCKED')


class SQLiteAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory(prefix='iat SYNTHETIC sqlite audit ')
        self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.db=sqlite_fixture(self.root)

    def run_audit(self,name='audit'):
        return audit_sources(dict(shadow_sqlite=self.db),self.root/name,authorized_offline_snapshot=True)

    def test_read_only_actual_b2_hash_contract_checkpoint_projection_and_range_semantics(self):
        before=fingerprint(self.db);mtime=self.db.stat().st_mtime_ns
        r=self.run_audit();s=r['sources']['shadow_sqlite']
        self.assertTrue(s['complete_scan']);self.assertTrue(s['unchanged'])
        self.assertEqual(s['integrity']['status'],'VERIFIED_SCOPED_CHECKSUMS')
        self.assertEqual(s['integrity']['engine_reduction_replay'],'NOT_RUN')
        self.assertEqual(s['statistics']['counts']['sqlite_events'],2)
        self.assertEqual(s['statistics']['counts']['range_tick_records'],2)
        self.assertEqual(s['statistics']['quote_field_coverage']['explicit_quote_availability_fields'],0)
        self.assertEqual(before,fingerprint(self.db));self.assertEqual(mtime,self.db.stat().st_mtime_ns)
        self.assertFalse(Path(str(self.db)+'-journal').exists())
        self.assertFalse(Path(str(self.db)+'-wal').exists())

    def test_active_writer_and_sidecars_are_rejected_without_checkpoint_or_repair(self):
        conn=sqlite3.connect(self.db,timeout=0)
        try:
            conn.execute('BEGIN EXCLUSIVE')
            r=self.run_audit('locked')
            self.assertFalse(r['sources']['shadow_sqlite']['complete_scan'])
        finally:conn.rollback();conn.close()
        sidecar=Path(str(self.db)+'-wal');sidecar.write_bytes(b'preserved evidence')
        r=self.run_audit('wal')
        self.assertIn('SQLITE_SIDECARS_OR_ACTIVE_SNAPSHOT_UNSUPPORTED',r['sources']['shadow_sqlite']['reason_codes'])
        self.assertEqual(sidecar.read_bytes(),b'preserved evidence')

    def test_event_chain_checkpoint_and_projection_corruption_are_not_repaired(self):
        original=self.db.read_bytes()
        cases=[("UPDATE events SET sha256=? WHERE seq=1",('a'*64,), 'SQLITE_EVENT_CHAIN_CORRUPT'),
               ("UPDATE checkpoint SET sha256=? WHERE id=1",('b'*64,), 'SQLITE_CHECKPOINT_CORRUPT'),
               ("DELETE FROM artifacts",(), 'SQLITE_ARTIFACT_PROJECTION_MISSING')]
        for i,(sql,args,expected) in enumerate(cases):
            with closing(sqlite3.connect(self.db)) as c:
                c.execute(sql,args);c.commit()
            before=fingerprint(self.db)
            r=self.run_audit('bad'+str(i))
            self.assertIn(expected,r['sources']['shadow_sqlite']['reason_codes'])
            self.assertEqual(before,fingerprint(self.db))
            self.db.write_bytes(original)

    def test_rehashed_source_packet_cannot_invent_a_missing_source_binding(self):
        with closing(sqlite3.connect(self.db)) as c:
            row=c.execute('SELECT body FROM events WHERE seq=1').fetchone()
            body=json.loads(row[0]);body['packet']['source_id']='d'*64
            c.execute('UPDATE events SET body=?,id=?,sha256=? WHERE seq=1',
                      (json.dumps(body),digest(body['packet']),digest(body)));c.commit()
        r=self.run_audit()
        self.assertIn('SQLITE_SOURCE_MISSING',r['sources']['shadow_sqlite']['reason_codes'])

    def test_unknown_schema_and_engine_versions_are_unsupported(self):
        with closing(sqlite3.connect(self.db)) as c:
            row=json.loads(c.execute('SELECT body FROM meta').fetchone()[0]);row['engine_version']='unknown '+SECRET
            c.execute('UPDATE meta SET body=?,sha256=?',(json.dumps(row),digest(row)));c.commit()
        r=self.run_audit();s=r['sources']['shadow_sqlite']
        self.assertIn('SQLITE_ENGINE_VERSION_UNSUPPORTED',s['reason_codes'])
        self.assertNotIn(SECRET,json.dumps(r))
        self.assertFalse(s['complete_scan'])
