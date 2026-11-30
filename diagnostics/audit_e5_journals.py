"""Offline E5 evidence audit. Never opens MT5 or starts/stops a collector."""
import argparse
from pathlib import Path
import sys
import traceback
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from iat.journal_audit import audit_sources, publish_readiness, MAX_LINE, AuditError
from iat.boundary_reproduction import verify


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('research','raw-candles','commentary','shadow-sqlite'):
        p.add_argument('--'+name)
    p.add_argument('--authorized-offline-snapshot', action='store_true', help='Operator attests authorized closed consistent copies, preserved with sidecar/source provenance; not independent approval')
    p.add_argument('--start-utc')
    p.add_argument('--end-utc')
    p.add_argument('--output-directory', required=True)
    p.add_argument('--max-record-bytes',type=int,default=MAX_LINE,help='Bounded JSONL record limit, up to16MiB; oversized records are never fully loaded')
    for name in ('m1','m5','original-report','calendar'):
        p.add_argument('--boundary-'+name)
    a = p.parse_args(argv)
    inputs = {name:getattr(a,name) for name in ('research','raw_candles','commentary','shadow_sqlite') if getattr(a,name)}
    try:
        r = audit_sources(inputs, a.output_directory, authorized_offline_snapshot=a.authorized_offline_snapshot, start=a.start_utc,end=a.end_utc,max_line=a.max_record_bytes)
    except AuditError as error:
        print('BLOCKED: '+str(error)+'; use a NEW private output directory and the documented snapshot/window requirements.')
        return 2
    except Exception as error:
        allowed={OSError:'OS_ERROR',PermissionError:'PERMISSION_ERROR',FileNotFoundError:'FILE_UNAVAILABLE',ValueError:'VALUE_INVALID',TypeError:'TYPE_INVALID',UnicodeEncodeError:'TEXT_ENCODING_FAILED'}
        kind=allowed.get(type(error),'UNEXPECTED_ERROR')
        locations=[str(f.lineno) for f in traceback.extract_tb(error.__traceback__) if Path(f.filename).name in ('journal_audit.py','evidence.py')]
        print('BLOCKED: AUDIT_OPERATION_FAILED '+kind+'; application lines='+','.join(locations))
        print('BLOCKED: use authorized closed local snapshots and a NEW private output directory outside Git. Existing sources are never modified. No completed audit is claimed.')
        return 2
    code = 3 if r['audit_status'] == 'COMPLETE' else 2
    b, boundary_failed = None, False
    boundary = [getattr(a,'boundary_'+k) for k in ('m1','m5','original_report','calendar')]
    if any(boundary):
        if not all(boundary):
            print('BLOCKED: BOUNDARY_INPUTS_MUST_BE_COMPLETE; journal report remains separate.')
            boundary_failed = True
            code = 2
        try:
            if not all(boundary):
                raise ValueError('BOUNDARY_INPUTS_MUST_BE_COMPLETE')
            b = verify(*boundary, Path(a.output_directory)/'boundary',start=a.start_utc,end=a.end_utc)
            print('Boundary: '+b['status']+'; '+(', '.join(b['reason_codes']) or 'NONE'))
            if b['status'] == 'BLOCKED':
                code = 2
        except Exception:
            print('BLOCKED: BOUNDARY_REPRODUCTION_INCOMPLETE; no mechanical match is claimed.')
            code = 2
            boundary_failed = True
    try:
        publish_readiness(a.output_directory,r,boundary=b,boundary_requested=any(boundary),boundary_failed=boundary_failed)
    except Exception:
        print('BLOCKED: READINESS_PUBLICATION_INCOMPLETE; no consolidated completion is claimed.')
        return 2
    print('Journal inspection: '+r['audit_status']+'; E5 DATA_NOT_QUALIFIED; historical performance UNMEASURED; WAIT; execution disabled.')
    return code


if __name__ == '__main__':
    raise SystemExit(main())
