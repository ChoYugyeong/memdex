"""Verify packaging integrity gates without network or changing a live runtime."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

SPEC = importlib.util.spec_from_file_location('sqlite_package_build', Path(__file__).resolve().parents[1] / 'packaging/windows/build.py')
build = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build)


class SQLiteRuntimeTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.runtime = self.root / 'runtime'
        self.runtime.mkdir()
        self.pin = dict(version='3.54.1', url='https://sqlite.org/2026/sqlite-fixture.zip', sha3_256='')
        pin_path = self.root / 'sqlite-runtime.json'
        self.pin_path = pin_path
        self.patches = [patch.object(build, '__file__', str(self.root / 'build.py')),
                        patch.object(build, 'REPO', self.root),
                        patch.object(build.platform, 'machine', return_value='AMD64'),
                        patch.object(build.sys, 'maxsize', 2**63-1)]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def fixture(self, files):
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w') as archive:
            for name, body in files.items():
                archive.writestr(name, body)
        data = out.getvalue()
        self.pin['sha3_256'] = hashlib.sha3_256(data).hexdigest()
        self.pin_path.write_text(json.dumps(self.pin), encoding='utf-8')
        return data

    def test_checksum_rejection_cannot_replace_runtime(self):
        data = self.fixture({'sqlite3.dll': b'expected'})
        with patch.object(build.urllib.request, 'urlopen', return_value=io.BytesIO(data + b'changed')):
            with self.assertRaisesRegex(SystemExit, 'SHA3-256 mismatch'):
                build.copy_sqlite_runtime(self.runtime)
        self.assertFalse((self.runtime / 'DLLs/sqlite3.dll').exists())

    def test_only_verified_dll_is_extracted_and_cache_is_reverified(self):
        data = self.fixture({'sqlite3.dll': b'expected', '../outside.txt': b'unused'})
        with patch.object(build.urllib.request, 'urlopen', return_value=io.BytesIO(data)):
            build.copy_sqlite_runtime(self.runtime)
        self.assertEqual((self.runtime / 'DLLs/sqlite3.dll').read_bytes(), b'expected')
        self.assertFalse((self.root / 'outside.txt').exists())
        cache = self.root / 'dist/dependencies/sqlite-fixture.zip'
        cache.write_bytes(b'tampered cache')
        with patch.object(build.urllib.request, 'urlopen') as fetch:
            with self.assertRaisesRegex(SystemExit, 'SHA3-256 mismatch'):
                build.copy_sqlite_runtime(self.runtime)
            fetch.assert_not_called()

    def test_packaged_runtime_check_executes_fts_json_and_exact_version(self):
        with patch.object(build.subprocess, 'run') as run:
            build.check_sqlite_runtime(self.runtime, self.pin)
        args = run.call_args.args[0]
        self.assertIn('3.54.1', args[-1])
        self.assertIn('fts5', args[-1])
        self.assertIn('json_extract', args[-1])
        self.assertTrue(run.call_args.kwargs['check'])


if __name__ == '__main__':
    unittest.main()
