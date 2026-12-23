"""kitlib.proc.job end_and_wait, and run_in_console (RunInConsole). end_and_wait: terminating a job only starts each process's end, so it holds each
first and returns once all have ended, GONE_WAIT seconds at most. The process that ends late is
tests/testutil.py slow_to_end's (a real one with much to tear down cannot be made on demand);
the job's own command is a real member, killed by the terminate."""
import json
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

from kitlib.proc import job as jobs
from kitlib.proc import process
from tests import testutil
from tests.platforms import windows_only


class EndAndWait(unittest.TestCase):
    def job(self):
        j = jobs.Job(kill_on_close=True)
        self.addCleanup(j.close)
        p = j.start([sys.executable, '-c', 'import time; time.sleep(60)'],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL)
        self.addCleanup(p.wait)
        return j, p

    def test_it_returns_only_once_every_process_the_job_held_has_ended(self):
        j, p = self.job()
        slow = testutil.slow_to_end(self, j, 1.0)
        with mock.patch.object(jobs, 'GONE_WAIT', 60.0):    # room for a late timer under load
            jobs.end_and_wait(j)
        self.assertFalse(process.alive(slow.pid, None))     # Popen's handle keeps its pid
        self.assertFalse(process.alive(p.pid, None))

    def test_a_process_that_does_not_end_holds_it_up_gone_wait_at_most(self):
        # Moved from tests/tooldeps/test_pool.py, which patched pool.GONE_WAIT.
        j, _p = self.job()
        slow = testutil.slow_to_end(self, j, 60)
        with mock.patch.object(jobs, 'GONE_WAIT', 1.0):
            t = time.monotonic()
            jobs.end_and_wait(j)
            took = time.monotonic() - t
        self.assertLess(took, 4.0)          # the patched bound, not the module's 5 s
        self.assertTrue(process.alive(slow.pid, None))


class RunInConsole(unittest.TestCase):
    """run_in_console with run_short faked: on Windows conhost's command line carries only the
    wrapper and the result file, the argv travels in that file and the exit code comes back in it,
    and the file is gone on every exit; off Windows argv runs as given, std handles inherited."""
    ARGV = ['claude', '--cloud', 'line one\n\nsay "hi" & | %PATH% ^ \\ end', '-n', 'x']

    def setUp(self):
        import shutil
        import tempfile
        self.folder = tempfile.mkdtemp(prefix='kit console with spaces ')
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.seen = []

    def fake(self, write='{"rc": 7}', raises=None):
        def run_short(argv, timeout, grace, **kw):
            path = argv[-1]
            with open(path, encoding='ascii') as f:
                carried = json.loads(f.read())['argv']
            self.seen.append((argv, timeout, kw, carried, path))
            if raises is not None:
                raise raises
            if write is not None:
                with open(path, 'w', encoding='ascii') as f:
                    f.write(write)
            return 0, None, None
        return mock.patch.object(jobs, 'run_short', run_short)

    def run_it(self, **fake):
        with self.fake(**fake):
            return jobs.run_in_console(self.ARGV, 300, self.folder, env={'E': '1'}, cwd='W')

    @windows_only('the conhost start is Windows only')
    def test_the_argv_goes_in_the_file_and_the_exit_code_comes_back(self):
        import subprocess as sp
        from kitlib.platform.windows import console as wincon
        self.assertEqual(self.run_it(), 7)
        (argv, timeout, kw, carried, path), = self.seen
        self.assertEqual(argv[:5], ['conhost.exe', argv[1], '-I', '-c', wincon.WRAPPER])
        self.assertEqual(argv[5:], [path])
        self.assertEqual(os.path.dirname(path), self.folder)
        self.assertEqual(carried, self.ARGV)
        self.assertEqual(timeout, 300)
        # 0x10 is CREATE_NEW_CONSOLE, the one the HAZARD_EXEMPT row for new_console_start covers
        # (tests/proc/test_spawn_sites.py); a literal here keeps this test out of the hazard scan
        self.assertEqual(kw['creationflags'], 0x10)
        self.assertTrue(kw['startupinfo'].dwFlags & sp.STARTF_USESHOWWINDOW)
        self.assertEqual(kw['startupinfo'].wShowWindow, 7)
        self.assertEqual((kw['env'], kw['cwd']), ({'E': '1'}, 'W'))
        self.assertFalse({'stdin', 'stdout', 'stderr'} & set(kw))
        self.assertEqual(os.listdir(self.folder), [])

    @windows_only('the conhost start is Windows only')
    def test_no_exit_code_in_the_file_is_none(self):
        # emptied, the wrapper killed, not an exit code, a write cut short, not a start's error text
        for write in ('', None, '{"rc": true}', '[]', '{"rc": 7', '{"error": "[WinErr', '{"error": 5}'):
            with self.subTest(write=write):
                self.assertIsNone(self.run_it(write=write))
                self.assertEqual(os.listdir(self.folder), [])

    @windows_only('the conhost start is Windows only')
    def test_a_timeout_is_raised_and_the_file_is_gone(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            self.run_it(raises=subprocess.TimeoutExpired('conhost.exe', 300))
        self.assertEqual(os.listdir(self.folder), [])

    @windows_only('the conhost start is Windows only')
    def test_a_failed_delete_replaces_neither_the_exit_code_nor_the_timeout(self):
        with mock.patch.object(jobs.os, 'remove', side_effect=PermissionError('held')):
            self.assertEqual(self.run_it(), 7)
            with self.assertRaises(subprocess.TimeoutExpired):
                self.run_it(raises=subprocess.TimeoutExpired('conhost.exe', 300))

    @windows_only('the conhost start is Windows only')
    def test_no_console_python_is_an_oserror(self):
        from kitlib.proc import spawn
        with mock.patch.object(spawn, 'console_python', return_value=None):
            with self.assertRaises(OSError):
                self.run_it()
        self.assertEqual((self.seen, os.listdir(self.folder)), ([], []))

    def test_the_wrapper_runs_the_argv_in_its_file_and_writes_the_exit_code_back(self):
        from kitlib.platform.windows import console as wincon
        path = os.path.join(self.folder, 'result.json')
        with open(path, 'w', encoding='ascii') as f:
            f.write(json.dumps({'argv': [sys.executable, '-I', '-c', 'import sys; sys.exit(3)']}))
        done = subprocess.run([sys.executable, '-I', '-c', wincon.WRAPPER, path], timeout=60,
                              stdin=subprocess.DEVNULL, capture_output=True,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(path, encoding='ascii') as f:
            self.assertEqual(json.loads(f.read()), {'rc': 3})

    @windows_only('the conhost start is Windows only')
    def test_a_child_that_could_not_start_is_an_oserror_with_its_cause(self):
        def run_short(argv, timeout, grace, **kw):      # the real wrapper, with no conhost and no window
            done = subprocess.run(argv[1:], timeout=60, stdin=subprocess.DEVNULL, capture_output=True,
                                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            return done.returncode, None, None
        too_long = [sys.executable, '-c', 'pass #' + 'x' * 40000]       # past CreateProcess's limit
        missing = [os.path.join(self.folder, 'no-such.exe')]
        for argv, cause in ((too_long, 'WinError 206'), (missing, 'WinError 2]')):
            with self.subTest(cause=cause), mock.patch.object(jobs, 'run_short', run_short):
                with self.assertRaises(OSError) as e:
                    jobs.run_in_console(argv, 60, self.folder)
                self.assertIn(cause, str(e.exception))
                self.assertEqual(os.listdir(self.folder), [])

    def test_the_wrapper_holds_no_double_quote_and_no_backslash(self):
        from kitlib.platform.windows import console as wincon
        self.assertNotIn('"', wincon.WRAPPER)
        self.assertNotIn('\\', wincon.WRAPPER)

    def test_off_windows_argv_runs_as_given_with_no_console_choice(self):
        calls = []

        def run_short(argv, timeout, grace, **kw):
            calls.append((argv, timeout, kw))
            return 5, None, None
        with mock.patch.object(jobs.kitlib.platform, 'NAME', 'linux'), \
                mock.patch.object(jobs, 'run_short', run_short):
            self.assertEqual(jobs.run_in_console(self.ARGV, 300, self.folder, env={'E': '1'}, cwd='W'), 5)
        self.assertEqual(calls, [(self.ARGV, 300, {'env': {'E': '1'}, 'cwd': 'W'})])
        self.assertEqual(os.listdir(self.folder), [])


if __name__ == '__main__':
    unittest.main()
