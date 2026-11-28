"""Recipient harness invariants. Never download, install, launch or touch an account."""

import base64
import io
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import hwp_blank_document


class RecipientContractTests(unittest.TestCase):
    def test_portable_fixture_is_exact_unsigned_serializer_content(self):
        encoded = (ROOT / 'scripts/recipient-blank.hwpx.b64').read_bytes()
        fixture = base64.b64decode(b''.join(encoded.splitlines()), validate=True)
        with patch.object(hwp_blank_document, 'APP_VERSION', '1.0.0-rc.5'):
            reference = hwp_blank_document.blank_document()
        with zipfile.ZipFile(io.BytesIO(fixture)) as actual, zipfile.ZipFile(io.BytesIO(reference)) as expected:
            self.assertEqual(actual.namelist(), expected.namelist())
            for name in expected.namelist():
                self.assertEqual(actual.read(name), expected.read(name))

    @unittest.skipUnless(os.name == 'nt', 'Windows PowerShell contracts')
    def test_ps51_rejects_non_release_inputs_before_network(self):
        script = r'''
$ErrorActionPreference='Stop'; Set-StrictMode -Version Latest
foreach ($name in 'test_published_install','recipient_media') {
    $tokens=$null; $errors=$null
    $null=[Management.Automation.Language.Parser]::ParseFile((Resolve-Path "scripts/$name.ps1"),[ref]$tokens,[ref]$errors)
    if ($errors) { exit 2 }
}
. ./scripts/recipient_media.ps1
foreach ($bad in 'main','latest','../tag','https://github.com/x/y','v1.2.3-build.001122334455/extra',"v1.2.3-build.001122334455`n") {
    try { Receive-Release $bad; exit 3 } catch { if ($_.Exception.Message -cne 'Release or observation contract mismatch') { exit 4 } }
}
exit 0
'''
        exe = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
        command = base64.b64encode(script.encode('utf-16le')).decode('ascii')
        subprocess.run([exe, '-NoProfile', '-NonInteractive', '-EncodedCommand', command], cwd=ROOT, check=True, timeout=15)


if __name__ == '__main__':
    unittest.main()
