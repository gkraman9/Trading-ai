"""Bounded offline journal inspection. No terminal, broker, approval or replay bridge.

Checks producer checksums, not provider authenticity. Source databases are never
opened through their writable Journal constructor. Only a disposable private audit
index is writable; it stores hashes/counters, never market rows or account text.
"""
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import math
import json
import re
import sqlite3

from iat.boundary_reproduction import safe_path, private_path
from iat.intelligence.strategy_replay import digest
from iat.replay_dataset import strict_json, utc

ROLES = ('research', 'raw_candles', 'commentary', 'shadow_sqlite')
MAX_LINE = 8 * 1024 * 1024
MAX_ROWS = 10000000
MAX_INDEX = 2000000
MAX_SPOOL = 256 * 1024 * 1024
HASH = re.compile('[a-f0-9]{64}')
SAFETY = dict(mode='READ_ONLY_SHADOW', signal='WAIT', execution_allowed=False,
              qualification='DATA_NOT_QUALIFIED', exness='BLOCKED', historical_validation='PENDING',
              historical_comparisons='NOT_RUN', historical_performance='UNMEASURED')
BLOCKERS = (
    'SOURCE_PROVENANCE_AND_USAGE_UNREVIEWED', 'NATIVE_M1_M5_LINEAGE_UNQUALIFIED',
    'NATIVE_RECEIPT_HISTORY_OR_REVIEWED_AVAILABILITY_CONTRACT_UNAVAILABLE',
    'BAR_FINALITY_AND_CORRECTIONS_UNREVIEWED', 'DATED_CALENDAR_AND_EXCEPTIONS_REQUIRED',
    'DATED_SPECIFICATION_AND_COST_EVIDENCE_REQUIRED', 'INDEPENDENT_SOURCE_AND_ADAPTER_REVIEWS_REQUIRED',
    'E5_ACTUAL_ADMISSION_AND_REPLAY_NOT_RUN', 'FROZEN_ANALYSIS_AGE_LIMITATION',
)


class AuditError(ValueError):
    pass


def require(ok, code):
    if not ok:
        raise AuditError(code)


def valid_hash(value):
    return type(value) is str and HASH.fullmatch(value) is not None


def fingerprint(path):
    h = sha256()
    size = 0
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            size += len(chunk)
            h.update(chunk)
    return dict(bytes=size, sha256=h.hexdigest())


def stamp(path):
    s = path.stat()
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns)


class Index:
    """On-disk bounded dedup/revision/projection state; fixed SQLite cache."""
    def __init__(self, directory, *, max_entries=MAX_INDEX, max_bytes=MAX_SPOOL):
        self.path = Path(directory) / 'audit-index.sqlite3'
        self.db = sqlite3.connect(self.path)
        self.db.execute('PRAGMA cache_size=-1024')
        self.db.execute('PRAGMA temp_store=FILE')
        page_size = self.db.execute('PRAGMA page_size').fetchone()[0]
        self.db.execute('PRAGMA max_page_count='+str(max(16, max_bytes//page_size)))
        self.db.execute('CREATE TABLE seen (bucket TEXT, k TEXT, v TEXT, PRIMARY KEY(bucket,k)) WITHOUT ROWID')
        self.count = 0
        self.operations = 0
        self.max_entries, self.max_bytes = max_entries, max_bytes

    def put(self, bucket, key, value):
        key = digest(key)
        old = self.db.execute('SELECT v FROM seen WHERE bucket=? AND k=?', (bucket, key)).fetchone()
        if old is None:
            require(self.count < self.max_entries, 'AUDIT_INDEX_ENTRY_LIMIT')
            self.db.execute('INSERT INTO seen VALUES (?,?,?)', (bucket, key, value))
            self.count += 1
        elif old[0] != value:
            self.db.execute('UPDATE seen SET v=? WHERE bucket=? AND k=?', (value, bucket, key))
        self.operations += 1
        if self.operations % 1024 == 0:
            self.db.commit()
            require(self.path.stat().st_size <= self.max_bytes, 'AUDIT_INDEX_DISK_LIMIT')
        return None if old is None else old[0]

    def missing_sources(self):
        return self.db.execute("SELECT count(*) FROM seen a LEFT JOIN seen b ON b.bucket='raw-source' AND b.k=a.k WHERE a.bucket='source-ref' AND b.k IS NULL").fetchone()[0]

    def close(self):
        self.db.close()


def finite_price(value):
    return type(value) in (int, float, str) and len(str(value)) <= 64 and math.isfinite(float(value)) and float(value) > 0


class Stats:
    def __init__(self, role, index, window=None, gap_seconds=30):
        self.role, self.index, self.window, self.gap_seconds = role, index, window, gap_seconds
        self.counts, self.issues, self.versions = Counter(), Counter(), Counter()
        self.coverage = {}
        self.last = {}
        self.frames = {tf: Counter() for tf in ('M1', 'M5')}
        self.frame_range = {tf: {} for tf in ('M1', 'M5')}
        self.delay = dict(count=0, min_ms=None, max_ms=None, sum_ms=0)

    def issue(self, code):
        self.issues[code] += 1

    def time(self, kind, value, *, chronological=False):
        try:
            t = utc(value)
        except (ValueError, TypeError, OverflowError):
            self.issue('TIMESTAMP_INVALID_OR_AMBIGUOUS')
            return None
        c = self.coverage.setdefault(kind, {})
        c['start_utc'] = min(c.get('start_utc', t.isoformat()), t.isoformat())
        c['end_utc'] = max(c.get('end_utc', t.isoformat()), t.isoformat())
        if chronological and kind in self.last:
            d = (t-self.last[kind]).total_seconds()
            if d < 0:
                self.issue('OBSERVATION_CLOCK_BACKWARD')
            elif d == 0:
                self.counts['same_observation_timestamp'] += 1
            elif d > self.gap_seconds:
                self.counts['nominal_observation_gaps'] += 1
        if chronological:
            self.last[kind] = t
        if self.window and not self.window[0] <= t < self.window[1]:
            self.counts['timestamps_outside_requested_window'] += 1
        return t

    def quote(self, q, acquisition=None, *, range_tick=False):
        self.counts['range_tick_records' if range_tick else 'quote_observations'] += 1
        self.counts['inspected_quote_representations'] += 1
        if type(q) is not dict:
            self.counts['quote_unavailable'] += 1
            return
        self.counts['bid_field_present'] += int('bid' in q)
        self.counts['ask_field_present'] += int('ask' in q)
        bid = finite_price(q.get('bid'))
        ask = finite_price(q.get('ask'))
        self.counts['valid_bid'] += int(bid)
        self.counts['valid_ask'] += int(ask)
        if bid and ask:
            if Decimal(str(q['bid'])) > Decimal(str(q['ask'])):
                self.issue('QUOTE_CROSSED')
            else:
                self.counts['valid_bid_ask_pairs'] += 1
        if q.get('price_basis') in ('OBSERVED_MT5_BID','BID'):
            self.counts['declared_bid_basis'] += 1
        elif q.get('price_basis') == 'OBSERVED_MT5_BID_ASK':
            self.counts['declared_bid_ask_basis'] += 1
        if q.get('timestamp_basis') == 'MT5_API_UTC_EPOCH_MILLISECONDS':
            self.counts['declared_mt5_epoch_basis'] += 1
        if 'sequence' in q and type(q['sequence']) is int and q['sequence'] >= 0:
            self.counts['explicit_sequence_fields'] += 1
        when = q.get('timestamp', q.get('observed_at_utc', q.get('occurred_at_utc')))
        t = self.time('tick_occurrence' if range_tick else 'quote_occurrence', when) if when is not None else None
        if t is None:
            self.counts['quote_occurrence_unavailable'] += 1
        if t is not None:
            for key, factor in (('epoch_milliseconds', 1000), ('epoch_seconds', 1)):
                if key in q:
                    epoch = (t-datetime(1970,1,1,tzinfo=timezone.utc))
                    expected = (epoch.days*86400000000 + epoch.seconds*1000000 + epoch.microseconds)//(1000000//factor)
                    if type(q[key]) is not int or q[key] != expected:
                        self.issue('QUOTE_EPOCH_TIMESTAMP_CONFLICT')
            key = [t.isoformat(), str(q.get('bid')), str(q.get('ask'))]
            if self.index.put(self.role+'-quote-occurrence', key, '1') is not None:
                self.counts['repeated_quote_occurrences'] += 1
            if acquisition is not None and not range_tick:
                delay = (acquisition-t).total_seconds()*1000
                self.delay['count'] += 1
                self.delay['sum_ms'] += delay
                self.delay['min_ms'] = min(self.delay['min_ms'] if self.delay['min_ms'] is not None else delay, delay)
                self.delay['max_ms'] = max(self.delay['max_ms'] if self.delay['max_ms'] is not None else delay, delay)
                if delay < 0:
                    self.issue('QUOTE_FUTURE_RELATIVE_TO_ACQUISITION')
        if 'available_at_utc' in q:
            a = self.time('explicit_quote_availability', q['available_at_utc'])
            if a is not None:
                self.counts['explicit_quote_availability_fields'] += 1
                if t is not None and t > a:
                    self.issue('QUOTE_FUTURE_RELATIVE_TO_AVAILABILITY')
        if 'id' in q and (not valid_hash(q['id']) or q['id'] != digest({k:v for k,v in q.items() if k != 'id'})):
            self.issue('QUOTE_ID_CHECKSUM_MISMATCH')
        if q.get('finality') == 'FINAL':
            self.counts['declared_quote_finality_fields'] += 1
        # Neither an observation ID nor a range-query receipt becomes a native tick sequence.

    def candles(self, frames, *, raw=False):
        if type(frames) is not dict:
            self.issue('CANDLE_BATCH_SCHEMA_UNSUPPORTED')
            return
        for tf, content in frames.items():
            if tf not in self.frames:
                self.issue('UNSUPPORTED_TIMEFRAME')
                continue
            rows = content.get('rates') if raw and type(content) is dict else content
            if type(rows) is not list or len(rows) > 10000:
                self.issue('CANDLE_BATCH_SCHEMA_OR_RESOURCE_LIMIT')
                continue
            seen, previous = set(), None
            period = 60 if tf == 'M1' else 300
            for row in rows:
                self.frames[tf]['raw_observations' if raw else 'normalized_observations'] += 1
                if type(row) is not dict:
                    self.issue('CANDLE_ROW_INVALID')
                    continue
                try:
                    if 'timestamp' in row:
                        t = utc(row['timestamp'])
                    else:
                        require(type(row.get('time')) is int, 'CANDLE_OPEN_TIMESTAMP_UNAVAILABLE')
                        t = datetime.fromtimestamp(row['time'], timezone.utc)
                    if t.microsecond or int(t.timestamp()) % period:
                        self.issue('CANDLE_TIMEFRAME_MISALIGNED')
                    if t in seen:
                        self.issue('DUPLICATE_CANDLE_WITHIN_BATCH')
                    if previous is not None and t < previous:
                        self.issue('CANDLE_BATCH_OUT_OF_ORDER')
                    elif previous is not None and (t-previous).total_seconds() > period:
                        self.frames[tf]['nominal_intrabatch_gaps'] += 1
                        self.frames[tf]['nominal_missing_grid_slots'] += int((t-previous).total_seconds()//period)-1
                    seen.add(t)
                    previous = t
                    values = [row[k] for k in ('open','high','low','close')]
                    require(all(finite_price(v) for v in values), 'CANDLE_OHLC_INVALID')
                    vals = [Decimal(str(v)) for v in values]
                    require(vals[1] >= max(vals) and vals[2] <= min(vals), 'CANDLE_OHLC_INVALID')
                    value_hash = digest([v.as_integer_ratio() for v in vals])
                    bucket = self.role+'-'+tf+('-raw' if raw else '-normalized')
                    old = self.index.put(bucket, t.isoformat(), value_hash)
                    if old is None:
                        self.frames[tf]['unique_raw_openings' if raw else 'unique_normalized_openings'] += 1
                    elif old != value_hash:
                        self.frames[tf]['changed_ohlc_at_same_opening'] += 1
                    else:
                        self.frames[tf]['repeated_identical_candles'] += 1
                    r = self.frame_range[tf]
                    r['first_open_utc'] = min(r.get('first_open_utc',t.isoformat()), t.isoformat())
                    r['last_open_utc'] = max(r.get('last_open_utc',t.isoformat()), t.isoformat())
                    if self.window and not self.window[0] <= t < self.window[1]:
                        self.frames[tf]['openings_outside_requested_window'] += 1
                    if 'closed_at_utc' in row:
                        closed = utc(row['closed_at_utc'])
                        self.frames[tf]['explicit_close_fields'] += 1
                        if closed <= t:
                            self.issue('CANDLE_DECLARED_CLOSE_INVALID')
                    if 'available_at_utc' in row:
                        available = utc(row['available_at_utc'])
                        self.frames[tf]['explicit_availability_fields'] += 1
                        if available < (utc(row['closed_at_utc']) if 'closed_at_utc' in row else t):
                            self.issue('CANDLE_AVAILABILITY_CONFLICT')
                    if row.get('finality') == 'FINAL':
                        self.frames[tf]['declared_finality_fields'] += 1
                    if 'revision' in row:
                        self.frames[tf]['explicit_revision_fields'] += 1
                    if type(row.get('revision')) is int and row['revision'] > 0:
                        self.frames[tf]['declared_corrected_rows'] += 1
                except (ValueError, KeyError, TypeError, OverflowError):
                    self.issue('CANDLE_ROW_OR_TIMESTAMP_INVALID')

    def observation(self, report, *, sqlite_packet=False):
        require(type(report) is dict, 'OBSERVATION_SCHEMA_INVALID')
        if report.get('symbol', 'XAUUSD') != 'XAUUSD':
            self.issue('SOURCE_SYMBOL_MISMATCH')
        if sqlite_packet and type(report.get('identity')) is dict and report['identity'].get('symbol') != 'XAUUSD':
            self.issue('SOURCE_SYMBOL_MISMATCH')
        key = 'received_at' if sqlite_packet else 'acquired_at_utc'
        acquired = self.time('acquisition', report.get(key), chronological=True) if report.get(key) else None
        if acquired is None:
            self.counts['acquisition_time_unavailable'] += 1
        if self.index.put(self.role+'-observation', digest(report), '1') is not None:
            self.counts['duplicate_observation_records'] += 1
        self.quote(report.get('quote'), acquired)
        if report.get('timestamp_basis') == 'MT5_API_DOCUMENTED_UTC_EPOCH_NOT_BROKER_WALL_CLOCK':
            self.counts['declared_mt5_epoch_basis'] += 1
        connection = report.get('connection')
        if type(connection) is dict:
            if connection.get('connected') is False:
                self.counts['explicit_disconnected_observations'] += 1
            generation = connection.get('connection_generation')
            if type(generation) is int and generation >= 0:
                old_generation = getattr(self, '_last_generation', None)
                if old_generation is not None and old_generation != generation:
                    self.counts['observed_connection_generation_changes'] += 1
                self._last_generation = generation
        else:
            self.counts['connection_metadata_unavailable'] += 1
        status = report.get('feed_status')
        self.counts['connected_observations' if status == 'CONNECTED' else 'nonconnected_or_unknown_observations'] += 1
        if sqlite_packet:
            capture = report.get('capture', {})
            require(type(capture) is dict, 'CAPTURE_SCHEMA_INVALID')
            ticks = capture.get('ticks', [])
            require(type(ticks) is list and len(ticks) <= 10000, 'CAPTURE_RESOURCE_LIMIT')
            previous_tick = None
            for tick in ticks:
                self.quote(tick, range_tick=True)
                if type(tick) is dict and 'timestamp' in tick:
                    t = utc(tick['timestamp'])
                    if previous_tick is not None and t <= previous_tick:
                        self.issue('RANGE_TICK_ORDER_OR_AMBIGUOUS_TIMESTAMP')
                    if capture.get('start') and capture.get('end') and not utc(capture['start']) <= t <= utc(capture['end']):
                        self.issue('RANGE_TICK_OUTSIDE_CAPTURE_WINDOW')
                    previous_tick = t
            if capture.get('status') != 'OBSERVED_RANGE' or report.get('errors'):
                self.counts['capture_unavailable_or_rejected'] += 1
        codes = report.get('reason_codes', []) if not sqlite_packet else report.get('errors', [])
        if type(codes) is list:
            for code in ('QUOTE_STALE','QUOTE_FUTURE','CLOCK_MOVED_BACKWARD','PROVIDER_DISCONNECTED',
                         'TERMINAL_DISCONNECTED','CLOSED_CANDLE_REVISION_DETECTED','CURRENT_QUOTE_OR_RECORDER_STALE'):
                self.counts[code] += int(code in codes)

    def result(self):
        return dict(counts=dict(sorted(self.counts.items())), issues=dict(sorted(self.issues.items())),
                    versions=dict(sorted(self.versions.items())), coverage=self.coverage,
                    frames={tf:dict(**dict(v), **self.frame_range[tf]) for tf,v in self.frames.items()},
                    acquisition_delay_ms=self.delay,
                    delay_semantics='DERIVED_BATCH_ACQUISITION_MINUS_OCCURRENCE_NOT_INDIVIDUAL_NATIVE_RECEIPT_PROOF',
                    quote_field_coverage={k:self.counts[k] for k in ('inspected_quote_representations','quote_observations','range_tick_records','bid_field_present','ask_field_present','valid_bid_ask_pairs','explicit_sequence_fields','explicit_quote_availability_fields')},
                    quote_field_scope='RECOGNIZED_INSPECTED_RECORDS_ONLY_NOT_UNPARSED_OR_UNAVAILABLE_RECORDS',
                    gap_semantics='NOMINAL_OBSERVATION_GAPS_NOT_VERIFIED_MISSING_TICKS_OR_SESSION_CLOSURES',
                    finality='UNESTABLISHED_DECLARATIONS_NOT_INDEPENDENT_EVIDENCE',
                    source_lineage='OBSERVED_JOURNAL_FIELDS_NOT_AUTHENTICATED_PROVIDER_LINEAGE')


def jsonl_records(path, stats, *, max_line=MAX_LINE, max_records=MAX_ROWS):
    """Bounded readline, including discard of oversized lines without retaining them."""
    h = sha256()
    size = 0
    with path.open('rb') as f:
        while True:
            line = f.readline(max_line+1)
            if not line:
                break
            h.update(line)
            size += len(line)
            stats.counts['physical_records'] += 1
            require(stats.counts['physical_records'] <= max_records, 'AUDIT_RECORD_LIMIT')
            if len(line) > max_line:
                while not line.endswith(b'\n'):
                    line = f.readline(max_line+1)
                    if not line:
                        break
                    h.update(line)
                    size += len(line)
                stats.counts['oversized_records'] += 1
                stats.issue('JSONL_RECORD_SIZE_LIMIT')
                continue
            if not line.endswith(b'\n'):
                stats.counts['unterminated_records'] += 1
                stats.issue('JSONL_UNTERMINATED_RECORD')
            try:
                value = strict_json(line)
                require(type(value) is dict, 'JSONL_OBJECT_REQUIRED')
            except (ValueError, UnicodeError, RecursionError):
                stats.counts['malformed_records'] += 1
                stats.issue('JSONL_MALFORMED_RECORD')
                continue
            stats.counts['valid_json_records'] += 1
            yield value
    stats.file_fingerprint = dict(bytes=size, sha256=h.hexdigest())


def audit_jsonl(path, role, stats, **limits):
    previous, chain_errors, checked = None, 0, 0
    for value in jsonl_records(path, stats, **limits):
        try:
            version_key = 'commentary_log_version' if role == 'commentary' else 'log_version'
            allowed = (2,3) if role == 'commentary' else (1,)
            require(type(value.get(version_key)) is int and value[version_key] in allowed, 'JOURNAL_SCHEMA_VERSION_UNSUPPORTED')
            stats.versions[str(value[version_key])] += 1
            if role == 'raw_candles':
                require(set(value) == {'log_version','source_id','raw'}, 'JOURNAL_FIELDS_UNSUPPORTED')
                require(type(value['raw']) is dict and valid_hash(value['source_id']), 'RAW_SOURCE_SCHEMA_INVALID')
                require(digest(value['raw']) == value['source_id'], 'RAW_SOURCE_CHECKSUM_MISMATCH')
                stats.index.put('raw-source', value['source_id'], '1')
                stats.candles(value['raw'], raw=True)
                checked += 1
            else:
                fields = ({'log_version','previous_entry_sha256','source_id','report','sha256'} if role == 'research' else
                          {'commentary_log_version','source_snapshot_id','claim_bundle_id','recorded_at_utc','commentary','previous_entry_sha256','execution_allowed','signal','sha256'})
                require(set(value) == fields, 'JOURNAL_FIELDS_UNSUPPORTED')
                require(valid_hash(value['sha256']) and digest({k:v for k,v in value.items() if k != 'sha256'}) == value['sha256'], 'JOURNAL_RECORD_CHECKSUM_MISMATCH')
                require(value['previous_entry_sha256'] == previous, 'JOURNAL_CHAIN_LINK_OR_PREFIX_MISMATCH')
                previous = value['sha256']
                checked += 1
                if role == 'research':
                    require(valid_hash(value['source_id']), 'RAW_SOURCE_SCHEMA_INVALID')
                    stats.index.put('source-ref',value['source_id'],'1')
                    report = value['report']
                    require(type(report) is dict and type(report.get('report_version')) is int and report['report_version'] == 1 and report.get('model_version') == 'IAT_LIVE_OBSERVER_V1', 'OBSERVATION_SCHEMA_INVALID')
                    require(valid_hash(report.get('snapshot_id')) and report['snapshot_id'] == digest({k:v for k,v in report.items() if k != 'snapshot_id'}), 'SNAPSHOT_CHECKSUM_MISMATCH')
                    require(report.get('execution_allowed') is False and report.get('signal') == 'WAIT' and report.get('mode') == 'READ_ONLY_SHADOW' and report.get('exness') == 'BLOCKED' and report.get('qualification') == 'DATA_NOT_QUALIFIED', 'JOURNAL_SAFETY_CONFLICT')
                    stats.observation(report)
                else:
                    require(value['execution_allowed'] is False and value['signal'] == 'WAIT', 'JOURNAL_SAFETY_CONFLICT')
                    stats.time('commentary_recorded', value['recorded_at_utc'], chronological=True)
                    stats.counts['commentary_not_native_market_events'] += 1
            stats.counts['recognized_records'] += 1
        except (ValueError, KeyError, TypeError, RecursionError):
            # Fixed vocabulary only: no exception payload, paths, field names or private prose.
            code = 'JOURNAL_RECORD_UNSUPPORTED_OR_INVALID'
            # AuditError codes are exclusively constants in this module.
            import sys
            error = sys.exc_info()[1]
            if type(error) is AuditError:
                code = str(error)
                if code.startswith('AUDIT_'):
                    raise
            stats.issue(code)
            chain_errors += 1
            if role != 'raw_candles' and valid_hash(value.get('sha256')):
                previous = value['sha256']
    return dict(contract='RAW_SOURCE_CONTENT_HASH_V1' if role == 'raw_candles' else 'PREVIOUS_ENTRY_SHA256_AND_RECORD_DIGEST',
                checked_records=checked, status='VERIFIED_SCOPED_CHECKSUMS' if checked and not chain_errors and checked == stats.counts['physical_records'] and not any(stats.counts[k] for k in ('malformed_records','oversized_records','unterminated_records')) else 'NOT_ESTABLISHED',
                provider_authenticity='NOT_ESTABLISHED')


B2_COLUMNS = {
    'meta': ('id','body','sha256'), 'sources': ('id','body'),
    'events': ('seq','id','body','sha256'), 'checkpoint': ('id','body','sha256'),
    'artifacts': ('kind','id','body'),
}


def sqlite_precheck(path, attested):
    require(attested is True, 'AUTHORIZED_CONSISTENT_OFFLINE_SNAPSHOT_REQUIRED')
    require(not any(Path(str(path)+s).exists() for s in ('-wal','-shm','-journal')), 'SQLITE_SIDECARS_OR_ACTIVE_SNAPSHOT_UNSUPPORTED')
    with path.open('rb') as f:
        header = f.read(100)
    require(len(header) == 100 and header[:16] == b'SQLite format 3\x00', 'SQLITE_HEADER_INVALID')
    require(header[18:20] == b'\x01\x01', 'SQLITE_WAL_SNAPSHOT_UNSUPPORTED')
    # Sidecar-free bytes alone do not prove absence of a live writer. Attestation
    # must refer to a closed consistent copy; no auto-snapshot/checkpoint is attempted.


def audit_sqlite(path, stats, *, attested, max_line=MAX_LINE, max_records=MAX_ROWS):
    sqlite_precheck(path, attested)
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=0)) as db:
        db.row_factory = sqlite3.Row
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, max_line)
        db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 65536)
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA cache_size=-1024')
        db.execute('BEGIN')
        objects = list(db.execute("SELECT name,type FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' LIMIT 32"))
        require(len(objects) < 32, 'SQLITE_SCHEMA_RESOURCE_LIMIT')
        tables = {r['name'] for r in objects if r['type'] == 'table'}
        require(tables == set(B2_COLUMNS) and all(r['type'] in ('table','index') for r in objects), 'SQLITE_SCHEMA_UNSUPPORTED')
        for table, columns in B2_COLUMNS.items():
            require(tuple(r[1] for r in db.execute('PRAGMA table_info('+table+')')) == columns, 'SQLITE_COLUMNS_UNSUPPORTED')
        require(db.execute('PRAGMA quick_check').fetchone()[0] == 'ok', 'SQLITE_INTEGRITY_FAILED')
        meta_rows = list(db.execute('SELECT id,body,sha256 FROM meta LIMIT 2'))
        require(len(meta_rows) == 1 and meta_rows[0]['id'] == 1, 'SQLITE_META_INVALID')
        meta = strict_json(meta_rows[0]['body'])
        require(digest(meta) == meta_rows[0]['sha256'], 'SQLITE_META_CHECKSUM_MISMATCH')
        require(type(meta) is dict and meta.get('schema_version') == 1 and meta.get('engine_version') == 'live-shadow-1.0.2', 'SQLITE_ENGINE_VERSION_UNSUPPORTED')
        require(set(meta) == {'schema_version','engine_version','research_specifications','context_sha256','intelligence_sha256','stage_b_protocol_sha256','configuration','calendar_sha256','source_kind'} and type(meta['schema_version']) is int, 'SQLITE_META_SCHEMA_UNSUPPORTED')
        require(meta.get('source_kind') in ('SYNTHETIC_FIXTURE','LIVE_MT5_OBSERVATIONS'), 'SQLITE_SOURCE_KIND_UNSUPPORTED')
        stats.versions['B2_SCHEMA_1_ENGINE_1.0.2'] += 1
        stats.counts['synthetic_source_declarations'] += int(meta['source_kind'] == 'SYNTHETIC_FIXTURE')
        source_count = 0
        for row in db.execute('SELECT id,body FROM sources'):
            source_count += 1
            require(source_count <= max_records, 'AUDIT_RECORD_LIMIT')
            source = strict_json(row['body'])
            require(digest(source) == row['id'], 'SQLITE_SOURCE_CHECKSUM_MISMATCH')
            require(type(source) is dict and set(source) == {'candles','raw_candles'}, 'SQLITE_SOURCE_SCHEMA_UNSUPPORTED')
            stats.candles(source['candles'])
            stats.candles(source['raw_candles'], raw=True)
        previous, count, last_state = meta_rows[0]['sha256'], 0, None
        from iat.live_shadow.store import safe_packet
        for row in db.execute('SELECT seq,id,body,sha256 FROM events ORDER BY seq'):
            count += 1
            require(count <= max_records, 'AUDIT_RECORD_LIMIT')
            body = strict_json(row['body'])
            require(type(body) is dict and set(body) == {'seq','previous_sha256','packet','effects','state_sha256','label','execution_allowed','orders_requested'}, 'SQLITE_EVENT_SCHEMA_UNSUPPORTED')
            require(row['seq'] == count and type(body['seq']) is int and body['seq'] == count and
                    body['previous_sha256'] == previous and digest(body) == row['sha256'] and
                    row['id'] == digest(body['packet']), 'SQLITE_EVENT_CHAIN_CORRUPT')
            require(body['execution_allowed'] is False and type(body['orders_requested']) is int and body['orders_requested'] == 0, 'JOURNAL_SAFETY_CONFLICT')
            p = body['packet']
            require(type(p) is dict and valid_hash(p.get('source_id')), 'SQLITE_PACKET_INVALID')
            raw = db.execute('SELECT body FROM sources WHERE id=?', (p['source_id'],)).fetchone()
            require(raw is not None, 'SQLITE_SOURCE_MISSING')
            source = strict_json(raw['body'])
            expanded = {k:v for k,v in p.items() if k != 'source_id'}
            expanded.update(source)
            try:
                safe_packet(expanded)
            except (ValueError, TypeError, KeyError):
                raise AuditError('SQLITE_PACKET_SCHEMA_INVALID') from None
            stats.observation(p, sqlite_packet=True)
            require(type(body['effects']) is list and len(body['effects']) <= 10000, 'SQLITE_EFFECTS_UNSUPPORTED')
            for effect in body['effects']:
                require(type(effect) is dict, 'SQLITE_EFFECTS_UNSUPPORTED')
                if effect.get('kind') in ('DECISION','INTENT','FILL','EXIT','UNRESOLVED'):
                    require(type(effect.get('id')) is str, 'SQLITE_EFFECTS_UNSUPPORTED')
                    stats.index.put('projection', [effect['kind'], effect['id']], digest(effect))
            previous, last_state = row['sha256'], body['state_sha256']
        checkpoint = list(db.execute('SELECT id,body,sha256 FROM checkpoint LIMIT 2'))
        require(len(checkpoint) == 1 and checkpoint[0]['id'] == 1, 'SQLITE_CHECKPOINT_INVALID')
        if last_state is None:
            from iat.live_shadow.processor import initial_state
            last_state = digest(initial_state())
        require(checkpoint[0]['sha256'] == last_state and digest(strict_json(checkpoint[0]['body'])) == last_state, 'SQLITE_CHECKPOINT_CORRUPT')
        artifact_count = 0
        for row in db.execute('SELECT kind,id,body FROM artifacts'):
            artifact_count += 1
            expected = stats.index.db.execute("SELECT v FROM seen WHERE bucket='projection' AND k=?", (digest([row['kind'],row['id']]),)).fetchone()
            require(expected is not None and row['body'] == json.dumps(strict_json(row['body']), sort_keys=True,separators=(',',':'),allow_nan=False) and digest(strict_json(row['body'])) == expected[0], 'SQLITE_ARTIFACT_PROJECTION_CORRUPT')
        expected_count = stats.index.db.execute("SELECT count(*) FROM seen WHERE bucket='projection'").fetchone()[0]
        require(artifact_count == expected_count, 'SQLITE_ARTIFACT_PROJECTION_MISSING')
        stats.counts.update(sqlite_events=count, sqlite_sources=source_count, sqlite_artifacts=artifact_count)
        db.rollback()  # End the read transaction only; source URI is mode=ro.
    sqlite_precheck(path, attested)
    return dict(contract='B2_V1_META_SOURCES_EVENTS_CHECKPOINT_PROJECTIONS', status='VERIFIED_SCOPED_CHECKSUMS',
                engine_reduction_replay='NOT_RUN', provider_authenticity='NOT_ESTABLISHED',
                snapshot_provenance=dict(authorization='OPERATOR_ATTESTED_NOT_INDEPENDENTLY_REVIEWED',
                    closed_consistent_sidecar_free_copy_attested=True, copy_time_utc=None,
                    original_source_hash=None, collector_engine_version='live-shadow-1.0.2',
                    source_kind=meta['source_kind'], source_metadata_sha256=meta_rows[0]['sha256'],
                    historical_code_authentication='NOT_ESTABLISHED_BY_VERSION_LABEL'))


def audit_sources(inputs, output_directory, *, authorized_offline_snapshot=False,
                  start=None, end=None, max_line=MAX_LINE, max_records=MAX_ROWS,
                  max_index=MAX_INDEX, max_spool=MAX_SPOOL, gap_seconds=30):
    """Private redacted report; caller supplies exact files, never discovers/opens MT5."""
    require(type(inputs) is dict and bool(inputs) and set(inputs) <= set(ROLES), 'AUDIT_SOURCE_ROLES_INVALID')
    require(type(authorized_offline_snapshot) is bool, 'OFFLINE_SNAPSHOT_ATTESTATION_INVALID')
    require(type(max_line) is int and 128 <= max_line <= 16*1024*1024 and
            type(max_records) is int and 1 <= max_records <= MAX_ROWS and
            type(max_index) is int and 1 <= max_index <= MAX_INDEX and
            type(max_spool) is int and 65536 <= max_spool <= MAX_SPOOL and
            type(gap_seconds) is int and 1 <= gap_seconds <= 86400, 'AUDIT_LIMITS_INVALID')
    require((start is None) == (end is None), 'WINDOW_BOUNDS_MUST_BE_PAIRED')
    try:
        window = (utc(start), utc(end)) if start is not None else None
    except (ValueError, TypeError, OverflowError):
        raise AuditError('AUDIT_UTC_WINDOW_INVALID_OR_AMBIGUOUS') from None
    require(window is None or window[0] < window[1], 'WINDOW_INVALID')
    out = safe_path(output_directory)
    private_path(out)
    require(not out.exists(), 'NEW_PRIVATE_OUTPUT_DIRECTORY_REQUIRED')
    # Refuse outputs containing, or contained by, any source directory. Do not create
    # temporary index files adjacent to evidence databases.
    for p in inputs.values():
        try:
            source = safe_path(p)
            require(not source.resolve().is_relative_to(out.resolve()), 'OUTPUT_CONTAINS_INPUT')
        except ValueError as e:
            if type(e) is AuditError:
                raise
    out.mkdir(parents=True, mode=0o700, exist_ok=False)
    from iat.evidence import AtomicEvidence
    result = dict(audit_version=1, kind='E5_OFFLINE_JOURNAL_AUDIT', status='FAIL',
                  audit_status='INCOMPLETE', reason_codes=['RUN_INCOMPLETE'], sources={},
                  requested_window=dict(start=window[0].isoformat(), end=window[1].isoformat()) if window else None,
                  window_semantics='AUDIT_ALL_BYTES_REPORT_OUTSIDE_TARGET_NOT_SILENT_FILTER',
                  limits=dict(max_line_bytes=max_line, max_records_per_source=max_records,
                              max_index_entries=max_index, max_spool_bytes=max_spool, observation_gap_seconds=gap_seconds),
                  evidence_classes=dict(observations='MEASURED_LOCAL_BYTES_ONLY',
                      snapshot='OPERATOR_ATTESTATION_NOT_INDEPENDENT_REVIEW',
                      independent_review='NOT_SUPPLIED', inference='NOMINAL_GAP_GEOMETRY_ONLY'),
                  safety=dict(signal='WAIT', execution_allowed=False),
                  e5_admission='NOT_RUN', e5_blockers=list(BLOCKERS), recommended_next_action='REVIEW_SOURCE_SPECIFIC_BLOCKERS',
                  **SAFETY)
    result['run_id'] = digest([list(sorted(inputs)), result['requested_window'],result['limits']])
    def sealed(r):
        return dict(r, sha256=digest({k:v for k,v in r.items() if k != 'sha256'}))
    def validate(r):
        require(all(r[k] == v and type(r[k]) is type(v) for k,v in SAFETY.items()), 'AUDIT_SAFETY_INVALID')
        require(r['sha256'] == digest({k:v for k,v in r.items() if k != 'sha256'}), 'AUDIT_REPORT_CHECKSUM_INVALID')
        require(r['e5_admission'] == 'NOT_RUN', 'AUDIT_CANNOT_ADMIT_DATA')
    writer = AtomicEvidence(out/'journal-audit.json', sealed(result), validator=validate)
    all_complete = True
    with TemporaryDirectory(prefix='.iat-audit-index-', dir=out) as temp:
        index = Index(temp, max_entries=max_index, max_bytes=max_spool)
        try:
            used = set()
            for role in ROLES:
                if role not in inputs:
                    continue
                stats = Stats(role, index, window, gap_seconds)
                before_stamp, path, inspected = None, None, None
                r = dict(availability='UNAVAILABLE', complete_scan=False, unchanged=None, file=None,
                         integrity=dict(status='NOT_ESTABLISHED'), reason_codes=[])
                try:
                    path = safe_path(inputs[role])
                    private_path(path)
                    require(path.is_file(), 'SOURCE_FILE_UNAVAILABLE')
                    require(path.resolve() not in used, 'SOURCE_FILE_REUSED_UNDER_DIFFERENT_ROLE')
                    used.add(path.resolve())
                    require(authorized_offline_snapshot, 'AUTHORIZED_CONSISTENT_OFFLINE_SNAPSHOT_REQUIRED')
                    require(path.stat().st_size <= 32*1024*1024*1024, 'AUDIT_FILE_SIZE_LIMIT')
                    if role == 'shadow_sqlite':
                        sqlite_precheck(path, authorized_offline_snapshot)
                    r['availability'] = 'AVAILABLE_OPERATOR_SELECTED_BYTES'
                    before_stamp = stamp(path)
                    if role == 'shadow_sqlite':
                        inspected = fingerprint(path)
                        r['integrity'] = audit_sqlite(path, stats, attested=authorized_offline_snapshot, max_line=max_line,max_records=max_records)
                    else:
                        r['integrity'] = audit_jsonl(path, role, stats, max_line=max_line, max_records=max_records)
                        inspected = stats.file_fingerprint
                    r['complete_scan'] = True
                    if stats.counts['timestamps_outside_requested_window'] or any(f['openings_outside_requested_window'] for f in stats.frames.values()):
                        stats.issue('SOURCE_DATE_SCOPE_MISMATCH')
                except (ValueError, OSError, sqlite3.Error, TypeError, KeyError, RecursionError, OverflowError) as error:
                    code = str(error) if type(error) is AuditError else ('SQLITE_SNAPSHOT_ACTIVE_INCONSISTENT_OR_RESOURCE_LIMIT' if isinstance(error, sqlite3.Error) else 'SOURCE_UNAVAILABLE_UNSAFE_OR_INVALID')
                    r['reason_codes'].append(code)
                    all_complete = False
                finally:
                    if path is not None and before_stamp is not None:
                        try:
                            after = fingerprint(path)
                            r['file'] = inspected
                            r['unchanged'] = (inspected == after and stamp(path) == before_stamp)
                            if not r['unchanged']:
                                r['reason_codes'].append('SOURCE_CHANGED_OR_INSPECTION_INCOMPLETE')
                                r['integrity']['status'] = 'NOT_ESTABLISHED'
                                all_complete = False
                        except OSError:
                            r['reason_codes'].append('SOURCE_RECHECK_UNAVAILABLE')
                            all_complete = False
                r['statistics'] = stats.result()
                r['all_records_recognized'] = (r['complete_scan'] and (role == 'shadow_sqlite' or stats.counts['recognized_records'] == stats.counts['physical_records']))
                r['reason_codes'] = sorted(set(r['reason_codes']) | set(stats.issues))
                result['sources'][role] = r
            if 'research' in inputs and 'raw_candles' in inputs:
                result['unmatched_raw_source_references'] = index.missing_sources()
                if result['unmatched_raw_source_references']:
                    result['e5_blockers'].append('RAW_SOURCE_REFERENCES_UNRESOLVED')
        finally:
            index.close()
    result.update(status='BLOCKED', audit_status='COMPLETE' if all_complete else 'INCOMPLETE', reason_codes=[])
    if not all_complete:
        result['reason_codes'].append('ONE_OR_MORE_SOURCE_INSPECTIONS_INCOMPLETE')
    if any(s['reason_codes'] for s in result['sources'].values()):
        result['reason_codes'].append('SOURCE_DIAGNOSTICS_REQUIRE_REVIEW')
    if 'shadow_sqlite' in inputs and not result['sources']['shadow_sqlite']['complete_scan']:
        result['recommended_next_action'] = 'SUPPLY_AUTHORIZED_CLOSED_CONSISTENT_SQLITE_SNAPSHOT_WITH_PROVENANCE'
    result = sealed(result)
    writer.publish(result)
    lines = ['E5 offline journal audit: '+result['audit_status'],
             'DATA_NOT_QUALIFIED; historical performance UNMEASURED; WAIT; execution disabled.']
    for role, value in result['sources'].items():
        lines.append(role+': complete_scan='+str(value['complete_scan'])+'; integrity='+value['integrity']['status'])
        lines.append('  reasons: '+(', '.join(value['reason_codes']) or 'NONE'))
    lines.append('E5 blockers: '+', '.join(result['e5_blockers']))
    with (out/'journal-audit.txt').open('x', encoding='utf-8', newline='\n') as f:
        f.write('\n'.join(lines)+'\n')
    return result


def publish_readiness(directory, journal, *, boundary=None, boundary_requested=False, boundary_failed=False):
    """A consolidated index, not an alternative dataset admission gate."""
    from iat.evidence import AtomicEvidence
    selected = None
    if boundary is not None:
        selected = dict(status=boundary['status'], report_sha256=boundary['sha256'],
                        window=boundary.get('window'), original_window=boundary.get('original_window'),
                        window_source=boundary.get('window_source'), reason_codes=boundary['reason_codes'],
                        unchanged_inputs={k:v['unchanged'] for k,v in boundary['input_integrity'].items()},
                        source_qualification='NOT_ESTABLISHED_BY_MECHANICAL_REPRODUCTION')
    r = dict(readiness_version=1,kind='E5_EVIDENCE_AUDIT_READINESS',status='BLOCKED',
             run_id=journal['run_id'], safety=dict(signal='WAIT',execution_allowed=False),
             journal_audit_sha256=journal['sha256'], journal_audit_status=journal['audit_status'],
             boundary_reproduction=selected, boundary_requested=boundary_requested,
             boundary_operation='INCOMPLETE' if boundary_failed else ('COMPLETED_RESEARCH' if boundary is not None else 'NOT_RUN'),
             evidence_scope='LOCAL_MECHANICAL_OBSERVATIONS_NOT_INDEPENDENT_SOURCE_QUALIFICATION',
             independent_review='NOT_SUPPLIED', e5_admission='NOT_RUN',
             blockers=journal['e5_blockers'], recommended_next_action=journal['recommended_next_action'],
             sources={role:dict(file=s['file'],complete_scan=s['complete_scan'],unchanged=s['unchanged'],
                 integrity=s['integrity'],statistics=s['statistics'],reason_codes=s['reason_codes'])
                 for role,s in journal['sources'].items()}, **SAFETY)
    def seal(value):
        return dict(value,sha256=digest(value))
    def validate(value):
        require(all(value[k] == v and type(value[k]) is type(v) for k,v in SAFETY.items()),'AUDIT_SAFETY_INVALID')
        require(value['sha256'] == digest({k:v for k,v in value.items() if k != 'sha256'}),'AUDIT_REPORT_CHECKSUM_INVALID')
    initial=dict(r,status='FAIL',boundary_reproduction=None,boundary_operation='RUN_INCOMPLETE')
    writer=AtomicEvidence(Path(directory)/'evidence-readiness.json',seal(initial),validator=validate)
    r=seal(r);writer.publish(r)
    lines=['E5 readiness: BLOCKED. Historical performance: UNMEASURED.',
           'Mechanical integrity is not provider authenticity, capture completeness or independent approval.',
           'Journal audit: '+journal['audit_status']+'; boundary: '+r['boundary_operation']]
    for role,s in r['sources'].items():
        q=s['statistics']['quote_field_coverage']
        lines += [role+': file fingerprint='+json.dumps(s['file'],sort_keys=True),
                  role+': complete_scan='+str(s['complete_scan'])+'; unchanged='+str(s['unchanged'])+'; integrity='+s['integrity']['status'],
                  '  quote representations='+str(q['inspected_quote_representations'])+'; Bid fields='+str(q['bid_field_present'])+'; Ask fields='+str(q['ask_field_present'])+'; explicit sequence fields='+str(q['explicit_sequence_fields']),
                  '  availability fields='+str(q['explicit_quote_availability_fields'])+'; range ticks are not individual receipts.',
                  '  acquisition coverage='+json.dumps(s['statistics']['coverage'].get('acquisition',{}),sort_keys=True),
                  '  M1/M5 batch coverage='+json.dumps(s['statistics']['frames'],sort_keys=True),
                  '  reason codes='+(', '.join(s['reason_codes']) or 'NONE')]
    if selected is not None:
        lines += ['Boundary result: '+selected['status']+'; original window='+json.dumps(selected['original_window'],sort_keys=True)]
    lines += ['Blockers: '+', '.join(r['blockers']), 'Next action: '+r['recommended_next_action'],
              'WAIT; execution_allowed=false; DATA_NOT_QUALIFIED; Exness BLOCKED; historical comparisons NOT_RUN.']
    with (Path(directory)/'evidence-readiness.txt').open('x',encoding='utf-8',newline='\n') as f:
        f.write('\n'.join(lines)+'\n')
    return r
