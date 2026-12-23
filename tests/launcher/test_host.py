"""Tests for kitlib.launcher.host.Host: git_ignored's git gets no console window when the
launcher runs with no console (a scheduled task), and keeps its answers; cloud and cli_version's
Runner calls."""
import os
import subprocess
import unittest
from unittest import mock

from kitlib.launcher import host as hostmod
from tests.platforms import windows_only


@windows_only("Windows only")
class GitIgnoredTest(unittest.TestCase):
    def call(self, console, rc=0):
        from kitlib.proc import job
        seen = {}

        def fake_run(argv, **kw):
            seen.update(kw, argv=argv)
            return subprocess.CompletedProcess(argv, rc, '', '')
        with mock.patch.object(job, "has_console", return_value=console), \
                mock.patch.object(hostmod.subprocess, "run", fake_run):
            answer = hostmod.Host(home="h", environ={}).git_ignored("repo", "p")
        return answer, seen

    def test_no_console_passes_no_window(self):
        from kitlib.platform.windows import win32
        answer, seen = self.call(console=False)
        self.assertEqual(seen["creationflags"], win32.CREATE_NO_WINDOW)
        self.assertEqual(seen["argv"], ['git', '-C', 'repo', 'check-ignore', '-q', 'p'])
        self.assertIs(answer, True)

    def test_console_parent_unchanged(self):
        answer, seen = self.call(console=True, rc=1)
        self.assertEqual(seen["creationflags"], 0)
        self.assertIs(answer, False)


class CloudRunnerTest(unittest.TestCase):
    """Host.cloud runs claude in a terminal of its own (a console_dir, made if missing);
    cli_version runs it piped. Both refuse when claude is not on PATH."""

    def setUp(self):
        import shutil
        import tempfile
        self.root = tempfile.mkdtemp(prefix='kit host cloud ')
        self.addCleanup(shutil.rmtree, self.root, True)
        self.temp = os.path.join(self.root, 'not', 'made yet')
        self.runs = []

    def runner(self, available=True):
        runs, temp = self.runs, self.temp

        class Runner(object):
            def __init__(self, home=None, environ=None):
                pass

            def available(self):
                return available

            def run(self, args, folder, cwd=None, console_dir=None):
                runs.append((list(args), folder, cwd, console_dir,
                             console_dir is not None and os.path.isdir(console_dir)))
                return 0, ''
        return mock.patch.multiple('kitlib.launcher.accounts', Runner=Runner), \
            mock.patch.object(hostmod.kuser, 'work_temp', return_value=temp)

    def test_cloud_runs_in_a_console_with_its_folder_made_and_cli_version_piped(self):
        a, b = self.runner()
        with a, b:
            h = hostmod.Host(home=self.root, environ={})
            self.assertEqual(h.cloud(['--cloud', 'p'], 'acct', 'wt', {}), (0, ''))
            h.cli_version('acct', {})
        self.assertEqual(self.runs, [(['--cloud', 'p'], 'acct', 'wt', self.temp, True),
                                     (['--version'], 'acct', None, None, False)])

    def test_no_kit_temp_folder_is_refused_with_nothing_started(self):
        from kitlib.launcher.settings import LaunchError
        a, _ = self.runner()
        with a, mock.patch.object(hostmod.kuser, 'work_temp', side_effect=RuntimeError('no home')):
            h = hostmod.Host(home=self.root, environ={})
            with self.assertRaisesRegex(LaunchError, r'No kit temp folder .*no home.*nothing was started'):
                h.cloud(['--cloud', 'p'], 'acct', 'wt', {})
        self.assertEqual(self.runs, [])

    def test_no_claude_on_path_is_refused_for_both(self):
        from kitlib.launcher.settings import LaunchError
        a, b = self.runner(available=False)
        with a, b:
            h = hostmod.Host(home=self.root, environ={})
            for call in (lambda: h.cloud(['--cloud', 'p'], 'acct', 'wt', {}),
                         lambda: h.cli_version('acct', {})):
                with self.assertRaisesRegex(LaunchError, 'not on PATH'):
                    call()
        self.assertEqual(self.runs, [])


if __name__ == "__main__":
    unittest.main()
