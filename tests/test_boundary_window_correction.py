"""Small invented boundary files; never reproduce private operator counts."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from io import StringIO
from contextlib import redirect_stdout
import json
import unittest
from iat.boundary_reproduction import verify
from iat.chart_benchmark import hashed
from diagnostics.verify_boundary_evidence import main
from test_boundary_reproduction import fixture, START, END


class BoundaryWindowCorrection(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory(prefix='iat SYNTHETIC exact window ')
        self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.inputs=fixture(self.root/'inputs')

    def test_omitted_bounds_use_validated_original_not_old_november14_default(self):
        r=verify(*self.inputs,self.root/'auto')
        self.assertEqual(r['window_source'],'ORIGINAL_REPORT')
        self.assertEqual(r['comparison']['status'],'MATCH')
        self.assertEqual(r['window']['end'],'2026-11-12T23:10:00+00:00')
        self.assertTrue(all(v['unchanged'] for v in r['input_integrity'].values()))

    def test_explicit_mismatch_blocks_before_any_recomputation_or_source_change(self):
        before=[p.read_bytes() for p in self.inputs]
        with patch('iat.boundary_reproduction.subprocess.run') as child:
            r=verify(*self.inputs,self.root/'mismatch',start=START,end='2026-11-14T00:00:00Z')
        child.assert_not_called()
        self.assertEqual(r['status'],'BLOCKED')
        self.assertIn('ORIGINAL_WINDOW_MISMATCH',r['reason_codes'])
        self.assertEqual(r['diagnostic']['status'],'NOT_RUN')
        self.assertEqual(before,[p.read_bytes() for p in self.inputs])

    def test_explicit_matching_bounds_and_utc_spelling_preserve_mechanical_match(self):
        r=verify(*self.inputs,self.root/'explicit',start=START.replace('Z','+00:00'),end=END)
        self.assertEqual(r['window_source'],'EXPLICIT_MATCHED_ORIGINAL')
        self.assertEqual(r['comparison']['status'],'MATCH')
        self.assertEqual(r['qualification'],'DATA_NOT_QUALIFIED')

    def test_original_november13_2200_scope_is_not_silently_extended(self):
        p=self.inputs[2];r=json.loads(p.read_text());r.pop('sha256')
        r['scope'].update(start='2026-11-11T00:00:00Z',end='2026-11-13T22:00:00Z')
        p.write_text(json.dumps(hashed(r)))
        actual=verify(*self.inputs,self.root/'reported-scope')
        self.assertEqual(actual['window']['end'],'2026-11-13T22:00:00+00:00')
        self.assertNotIn('ORIGINAL_WINDOW_MISMATCH',actual['reason_codes'])
        self.assertEqual(actual['diagnostic']['exit_code'],3)
        self.assertNotEqual(actual['status'],'LOCAL_MECHANICAL_MATCH')

    def test_one_bound_and_invalid_original_scope_fail_closed(self):
        r=verify(*self.inputs,self.root/'one',start=START)
        self.assertIn('WINDOW_BOUNDS_MUST_BE_PAIRED',r['reason_codes'])
        p=self.inputs[2];value=json.loads(p.read_text());value.pop('sha256');value['scope']['end']='bad private timestamp'
        p.write_text(json.dumps(hashed(value)))
        r=verify(*self.inputs,self.root/'invalid')
        self.assertIn('ORIGINAL_WINDOW_INVALID',r['reason_codes'])
        self.assertNotIn('bad private',json.dumps(r))

    def test_cli_omits_bounds_and_powershell_resolves_paths_after_param_block(self):
        args=[]
        for name,path in zip(('m1','m5','original-report','calendar'),self.inputs):args += ['--'+name,str(path)]
        with redirect_stdout(StringIO()):code=main(args+['--output-directory',str(self.root/'cli')])
        self.assertEqual(code,3)
        script=Path('diagnostics/Verify-IATBoundaryEvidence.ps1').read_text()
        self.assertNotIn('Join-Path',script.split('Set-StrictMode')[0])
        self.assertNotIn('$PSScriptRoot',script.split('Set-StrictMode')[0])
        self.assertIn('Split-Path -Parent $PSCommandPath',script)
        self.assertIn("'--start-utc',$StartUtc",script)
        self.assertIn("'--end-utc',$EndUtc",script)
