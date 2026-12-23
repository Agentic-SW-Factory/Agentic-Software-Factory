"""launch.py cloud (kitlib.launcher.cloud): a cloud session from a linked worktree's pushed branch, its
brief checked, the upload turned off; every refusal starts nothing."""
import os
import unittest

from kitlib.git import repo as gitrepo
from kitlib.launcher import cloud
from kitlib.launcher.settings import LaunchError
from tests.gitfixture import TempRepo
from tests.launcher.fakes import FakeHost, Home, trust
from tests.realgit import real_git

BRIEF = 'Build the world graph and commit it.\n'


class CloudCase(unittest.TestCase):
    def setUp(self):
        self.repo = TempRepo()
        self.addCleanup(self.repo.cleanup)
        self.wt = self.repo.worktree('graph')          # on kit/graph
        self.sha = self.repo.head(self.wt)
        self.h = Home(self, accounts=('1',))
        self.host = FakeHost(self.h.root)
        self.host.where = gitrepo.LINKED
        self.host.common = self.repo.common_dir()
        trust(self.h.accounts['1'][0], self.wt)

    def brief(self, text=BRIEF):
        with open(os.path.join(self.wt, 'brief.md'), 'w', encoding='utf-8') as f:
            f.write(text)
        return 'brief.md'

    def start(self, text=BRIEF, plan=False):
        return cloud.start(self.h.settings, self.host, self.wt, self.brief(text), account='1', plan=plan)

    def refused(self, text=BRIEF, says=''):
        with self.assertRaises(LaunchError) as e:
            self.start(text)
        self.assertIn(says, str(e.exception))
        self.assertIn('Nothing was started', str(e.exception))
        self.assertEqual(self.host.clouds, [])
        return str(e.exception)


class Starts(CloudCase):
    def test_the_cloud_call_carries_the_branch_sha_brief_folder_and_no_upload(self):
        from unittest import mock
        marks = {'PM_KIT_ROLE': 'coordinator', 'CLAUDE_CODE_ENTRYPOINT': 'cli',
                 'CLAUDE_CODE_DISABLE_FEATURE_FLAGS': '0'}
        with mock.patch.dict(os.environ, marks):
            out = self.start()
        (args, folder, cwd, env), = self.host.clouds
        self.assertEqual(args[0], '--cloud')
        self.assertEqual(args[2:], ['-n', 'repo-cloud-graph'])
        self.assertIn('kit/graph', args[1])
        self.assertIn(self.sha, args[1])
        self.assertTrue(args[1].endswith(BRIEF))
        self.assertIn('Co-Authored-By: Claude <your model> <noreply@anthropic.com>', args[1])
        self.assertEqual(cwd, self.wt)
        self.assertEqual(folder, self.h.accounts['1'][0])
        self.assertEqual(env.get('CLAUDE_CODE_DISABLE_FEATURE_FLAGS'), '1')
        self.assertNotIn('PM_KIT_ROLE', env)
        self.assertNotIn('CLAUDE_CODE_ENTRYPOINT', env)
        self.assertEqual(self.host.fetched, [self.wt])
        self.assertEqual(self.host.versions, [folder])
        self.assertIn('Started the cloud session repo-cloud-graph', out[-1])
        self.assertIn('find it by name', out[-1])

    def test_a_noreply_address_and_a_git_remote_url_are_allowed(self):
        self.start('Push to git@github.com:example/repo.git; trailer <noreply@anthropic.com>.\n')
        self.assertEqual(len(self.host.clouds), 1)

    def test_a_url_with_home_or_users_in_its_path_is_allowed(self):
        self.start('See https://example.com/home/ and http://example.com/Users/x for the API.\n')
        self.assertEqual(len(self.host.clouds), 1)

    def test_what_if_fetches_and_starts_nothing(self):
        out = self.start(plan=True)
        self.assertEqual((self.host.clouds, self.host.fetched, self.host.versions), ([], [], []))
        self.assertTrue(any('CLAUDE_CODE_DISABLE_FEATURE_FLAGS=1' in line for line in out))
        self.assertTrue(any('-n repo-cloud-graph' in line for line in out))

    def test_a_timeout_or_a_lost_exit_code_says_the_session_may_have_started(self):
        from kitlib.launcher import accounts as A
        for said in (A.TIMED_OUT % A.TIMEOUT, A.NO_RESULT):
            with self.subTest(said=said):
                self.host.cloud_result = (None, said)
                out = self.start()
                self.assertIn('may have started', out[-1])
                self.assertNotIn('Nothing was started', out[-1])

    def test_a_nonzero_exit_says_nothing_was_started_and_the_message_is_not_kept(self):
        self.host.cloud_result = (1, '')
        with self.assertRaises(LaunchError) as e:
            self.start()
        self.assertIn('exited 1', str(e.exception))
        self.assertIn('Nothing was started', str(e.exception))
        self.assertIn('not kept', str(e.exception))

    def test_a_cli_that_could_not_run_is_refused_not_maybe_started(self):
        self.host.cloud_result = (None, 'cannot run claude: [WinError 206] The filename or extension is too long')
        with self.assertRaises(LaunchError) as e:
            self.start()
        self.assertIn('did not run', str(e.exception))
        self.assertIn('Nothing was started', str(e.exception))


class Refusals(CloudCase):
    def test_a_main_checkout_is_refused(self):
        self.host.where = gitrepo.MAIN
        self.refused(says='a main checkout')
        self.assertEqual(self.host.fetched, [])

    def test_head_not_on_origin_is_refused(self):
        self.host.origin = False
        self.refused(says='not on origin')

    def test_git_failing_to_say_is_refused(self):
        self.host.origin = None
        self.refused(says='not known to be on origin')

    def test_a_drive_letter_path_is_refused(self):
        for path in ('C:\\work\\x.txt', 'see D:/data/x'):
            with self.subTest(path=path):
                self.refused('Read %s first.\n' % path, says='a local path')

    def test_a_home_path_is_refused(self):
        for path in ('~/notes.md', 'a file under /home/', 'a file under /Users/', '%USERPROFILE%', '$HOME',
                     '${HOME}', '$' + 'env:USERPROFILE',   # brief text on any platform, not shell output
                     '%APPDATA%', '%LOCALAPPDATA%'):
            with self.subTest(path=path):
                self.refused('Read %s first.\n' % path, says='a local path')

    def test_an_msys_drive_path_and_a_share_are_refused(self):
        for path in ('/z/x', '//server/share'):
            with self.subTest(path=path):
                self.refused('Read %s first.\n' % path, says='a local path')

    def test_an_old_cli_or_an_unread_version_is_refused(self):
        for result in ((0, '2.1.318 (Claude Code)\n'), (0, 'no version here'), (1, 'error'), (None, 'cannot run')):
            with self.subTest(result=result):
                self.host.version_result = result
                self.refused(says='a cloud start needs 2.1.319 or later')

    def test_an_email_address_is_refused(self):
        self.refused('Ask someone@example.com about it.\n', says='an email address')

    def test_a_host_with_no_upload_switch_is_refused(self):
        from unittest import mock
        with mock.patch.object(cloud.registry, 'host_module', return_value=object()):
            self.refused(says='no way to turn off the local upload')

    def test_an_untrusted_worktree_is_refused_before_any_fetch_also_under_what_if(self):
        trust(self.h.accounts['1'][0])
        for plan in (False, True):
            with self.subTest(plan=plan):
                with self.assertRaisesRegex(LaunchError, 'does not trust'):
                    self.start(plan=plan)
        self.assertEqual((self.host.clouds, self.host.fetched, self.host.versions), ([], [], []))

    def test_a_missing_brief_is_refused(self):
        with self.assertRaises(LaunchError):
            cloud.start(self.h.settings, self.host, self.wt, 'no-such.md', account='1')
        self.assertEqual(self.host.clouds, [])


@real_git('git branch -r --contains: the fake lacks --contains')
class OnOrigin(unittest.TestCase):
    """Host.on_origin against a repository with a bare origin: kitlib.git.cmd's fetch, then
    `branch -r --contains HEAD`."""

    def setUp(self):
        from kitlib.launcher.host import Host
        self.repo = TempRepo(bare_remote=True)
        self.addCleanup(self.repo.cleanup)
        self.wt = self.repo.worktree('graph')
        self.on_origin = Host.on_origin

    def test_a_pushed_head_is_on_origin(self):
        self.assertIs(self.on_origin(None, self.wt), True)

    def test_an_unpushed_commit_is_not(self):
        self.repo.write('new.txt', 'x\n', root=self.wt)
        self.repo.commit('unpushed', 'new.txt', cwd=self.wt)
        self.assertIs(self.on_origin(None, self.wt), False)

    def test_a_fetch_that_fails_says_nothing(self):
        self.repo.git('remote', 'set-url', 'origin', os.path.join(self.repo.base, 'no-such.git'))
        self.assertIsNone(self.on_origin(None, self.wt))


if __name__ == '__main__':
    unittest.main()
