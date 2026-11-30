"""Personal DEMO experiment only; no SDK initialization during offline ValidateOnly."""
import argparse
import json
import secrets
import sys
import threading
import time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from iat.experimental_demo.core import ExperimentConfig, Ledger, DemoAdapter, private_path
from iat.demo_execution.policy import Blocked, need
from iat.demo_execution.readiness import inspect_terminal
from iat.replay_dataset import strict_json
from iat.session_config import load_session_config


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--config');p.add_argument('--state-directory');p.add_argument('--session-config')
    p.add_argument('--terminal-path');p.add_argument('--port',type=int,default=8770)
    p.add_argument('--validate-only',action='store_true');p.add_argument('--inspect-demo',action='store_true')
    p.add_argument('--activate-demo',action='store_true')
    p.add_argument('--acknowledge-dedicated-terminal',action='store_true')
    p.add_argument('--acknowledge-unqualified-experiment',action='store_true')
    a=p.parse_args(argv);sdk=None;ledger=None
    try:
        need(not(a.validate_only and a.activate_demo),'VALIDATE_ONLY_CANNOT_ACTIVATE')
        need(not a.inspect_demo or a.validate_only,'INSPECTION_REQUIRES_VALIDATE_ONLY')
        need(1024<=a.port<=65535,'PORT_INVALID')
        config=None
        if a.config:
            path=private_path(a.config);need(path.stat().st_size<=65536,'CONFIG_TOO_LARGE')
            config=ExperimentConfig(**strict_json(path.read_bytes()))
        calendar=load_session_config(a.session_config) if a.session_config else None
        result=dict(status='OFFLINE_VALIDATE_ONLY',orders_sent=0,execution_allowed=False,
                    historical_validation='PENDING',historical_comparisons='NOT_RUN',qualification='DATA_NOT_QUALIFIED',
                    exness_calendar='BLOCKED',historical_performance='UNMEASURED',signal='WAIT',
                    reason_codes=['DEMO_CONFIG_REQUIRED'] if config is None else [],config_sha256=config.sha256 if config else None,
                    calendar_supplied=calendar is not None,atomic_account_binding=False)
        if a.validate_only and not a.inspect_demo:
            print(json.dumps(result,sort_keys=True));return 0 if config else 2
        need(sys.platform=='win32' and sys.version_info[:2]==(3,11),'WINDOWS_PYTHON_311_REQUIRED')
        need(a.terminal_path and Path(a.terminal_path).is_file(),'EXPLICIT_DEDICATED_TERMINAL_PATH_REQUIRED')
        if not a.validate_only:
            need(config is not None and a.state_directory,'PRIVATE_CONFIG_AND_STATE_REQUIRED')
            need(a.activate_demo and a.acknowledge_dedicated_terminal and a.acknowledge_unqualified_experiment,'EXPLICIT_EXPERIMENT_ACTIVATION_REQUIRED')
            ledger=Ledger(a.state_directory,config)
        import MetaTrader5 as sdk
        need(sdk.initialize(a.terminal_path,timeout=10000) is True,'TERMINAL_INITIALIZATION_FAILED')
        if a.validate_only:
            result['terminal']=inspect_terminal(sdk,config.expected_account_fingerprint if config else '',include_fingerprint=True)
            # Read-only inspection never orders, logs in or changes terminal settings.
            result['status']='LOCAL_DEMO_INSPECTION_ONLY'
            print(json.dumps(result,sort_keys=True));return 0 if result['terminal']['demo_verified'] else 2
        adapter=DemoAdapter(sdk,config,ledger,armed=True)
        adapter.guard();adapter.reconcile()
        from iat.experimental_demo.runtime import Runtime
        from iat.experimental_demo.dashboard import create_app
        from werkzeug.serving import make_server
        runtime=Runtime(adapter,calendar)
        # Bind socket before polling; fail before any execution if port is occupied.
        server=make_server('127.0.0.1',a.port,create_app(runtime,secrets.token_hex(32)),threaded=True)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        print('Personal DEMO experiment. New entries PAUSED. Open http://127.0.0.1:'+str(a.port))
        print('Formal qualification/calendar unchanged. START cannot bypass unavailable session assurance. Ctrl+C stops the process, not broker-side stops.')
        try:
            while True:
                runtime.tick();time.sleep(1)
        finally:
            adapter.entries=False;server.shutdown();server.server_close()
    except Blocked as exc:
        print(json.dumps(dict(status='BLOCKED',reason_codes=[exc.code],signal='WAIT',execution_allowed=False)));return 2
    except KeyboardInterrupt:
        print('Stopped. Broker-side protective stops remain; inspect dedicated DEMO terminal for any outstanding exposure.');return 0
    except Exception:
        print('BLOCKED: configuration, terminal, private ledger or local server unavailable. Inspect DEMO terminal; no automatic order retries.');return 2
    finally:
        if sdk is not None: sdk.shutdown()
        if ledger is not None: ledger.close()


if __name__=='__main__':raise SystemExit(main())
