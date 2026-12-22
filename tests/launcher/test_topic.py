"""launch.py topic (kitlib/launcher/start.py topic): a plain session (no --agent) marked
PM_KIT_ROLE=topic, named topic-<slug>, started in a linked worktree with its brief. Each refusal
starts nothing. Dry runs (plan=True) and real runs on a FakeHost, so no case opens a window.
launch.py plain (start.plain): a plain session in <AGENT_TEMP>/plain-session, in Plain."""
import os
import unittest
from unittest import mock

from kitlib.git import repo as gitrepo
from kitlib.launcher import start, window
from kitlib.launcher import settings as S
from tests.launcher import fakes
from tests.launcher.fakes import role_of, session
from tests.launcher import test_start
from tests.launcher.test_start import Base


class Topic(Base):
    def setUp(self):
        Base.setUp(self)
        self.host.where = gitrepo.LINKED
        self.brief = os.path.join(self.repo, 'topic-brief.md')
        with open(self.brief, 'w', encoding='utf-8') as f:
            f.write('brief')

    def topic(self, plan=True, **kw):
        args = dict(worktree=self.repo, slug='brain-ui', brief=self.brief, account='1', plan=plan)
        args.update(kw)
        return '\n'.join(start.topic(self.h.settings, self.host, **args))

    def refused(self, msg, **kw):
        with self.assertRaises(S.LaunchError) as c:
            self.topic(**kw)
        self.assertIn(msg, str(c.exception))
        self.assertEqual(self.host.opened, [])
        return c.exception

    def test_a_dry_run_is_a_plain_session_marked_topic_and_named_topic_slug(self):
        out = self.topic()
        self.assertIn('Would open a new window running:', out)
        self.assertNotIn('--agent', out)
        self.assertEqual(role_of(out), window.TOPIC)
        self.assertIn("--remote-control 'topic-brain-ui' -n 'topic-brain-ui' ", out)
        self.assertIn('Set-Location %s' % window.q(self.repo), out)
        self.assertIn('Read your brief %s first' % self.brief, out)
        self.assertIn("stop --name 'topic-brain-ui'", out)
        self.assertEqual(self.host.opened, [])

    def test_the_first_message_pulls_with_the_session_key_and_files_no_records(self):
        """The session never reads its role file: the prompt carries the pull form and the add rule."""
        out = self.topic()
        self.assertIn('--session <key> pull <ID>', out)
        self.assertIn('Create no records: backlog.py add is refused for this session', out)
        self.assertIn('When the owner says the work is done', out)

    def test_a_real_run_opens_one_window_with_the_mark(self):
        self.topic(plan=False)
        text, = self.host.opened
        self.assertEqual(role_of(text), 'topic')
        self.assertNotIn('--agent', text)

    def test_a_relative_brief_is_read_from_the_worktree(self):
        self.assertIn('Read your brief %s first' % self.brief, self.topic(brief='topic-brief.md'))

    def test_a_main_checkout_is_refused(self):
        self.host.where = gitrepo.MAIN
        self.refused('is not a linked worktree (a main checkout)')

    def test_a_folder_git_cannot_place_is_refused(self):
        self.host.where = gitrepo.UNKNOWN
        self.refused('is not a linked worktree')

    def test_a_missing_folder_is_refused(self):
        self.refused('No folder at', worktree=os.path.join(self.repo, 'no-such'))

    def test_a_missing_brief_is_refused(self):
        self.refused('No brief file at', brief=os.path.join(self.repo, 'missing.md'))
        self.refused('Give --brief', brief=None)

    def test_a_bad_slug_is_refused(self):
        self.refused("--slug 'X'", slug='X')

    def test_a_live_topic_session_of_the_name_is_refused(self):
        self.host.procs = [session(4242, 'topic-brain-ui', agent='x')]
        self.refused("A session named 'topic-brain-ui' is already running (PID 4242)")


class CodexTopic(Base):
    """topic with cli_host codex (launch.py topic --host codex): a Codex root (CodexRoot's adapter
    command) marked topic, with no account, headroom or running-session check."""

    def setUp(self):
        test_start.CodexRoot.setUp(self)        # its adapter command, kit and binary (not its tests)
        self.host.where = gitrepo.LINKED
        self.brief = os.path.join(self.repo, 'topic-brief.md')
        with open(self.brief, 'w', encoding='utf-8') as f:
            f.write('brief')

    def topic(self, plan=False, **kw):
        args = dict(worktree=self.repo, slug='art', brief=self.brief, plan=plan, cli_host='codex')
        args.update(kw)
        return '\n'.join(start.topic(self.h.settings, self.host, **args))

    def test_it_opens_a_codex_window_marked_topic_that_reports_through_the_owner(self):
        out = self.topic(model='gpt-6.3-astra')
        text, = self.host.opened
        self.assertEqual(self.host.open_kw, [{'cli_host': 'codex'}])
        self.assertEqual(role_of(text), window.TOPIC)
        self.assertIn('shell_environment_policy.set.PM_KIT_ROLE="topic"', text)
        self.assertIn("--model 'gpt-6.3-astra'", text)
        self.assertNotIn('You are the kit coordinator', text)
        self.assertNotIn('--remote-control', text)
        self.assertIn('tell the owner, for the coordinator your brief names', text)
        self.assertNotIn('auto picked account', out)
        self.assertIn('close its window', out)

    def test_a_dry_run_opens_nothing(self):
        out = self.topic(plan=True)
        self.assertIn('Would open a new window running:', out)
        self.assertEqual(role_of(out), window.TOPIC)
        self.assertEqual(self.host.opened, [])

    def test_the_effort_is_codexs(self):
        self.topic(effort='ultra')
        self.assertIn('model_reasoning_effort="ultra"', self.host.opened[0])

    def test_force_and_the_claude_only_flags_are_refused(self):
        for flag, kw in (('--account', {'account': '2'}), ('--force', {'force': True}), ('--mcp', {'mcp': ('x',)}),
                         ('--autocompact', {'autocompact': 0}), ('--permission-mode', {'permission_mode': 'auto'})):
            with self.subTest(flag=flag):
                with self.assertRaisesRegex(S.LaunchError, '^--host codex: drop %s: .+ Nothing was started.$' % flag):
                    self.topic(**kw)
        self.assertEqual(self.host.opened, [])

    def test_a_main_checkout_is_still_refused(self):
        self.host.where = gitrepo.MAIN
        with self.assertRaisesRegex(S.LaunchError, 'is not a linked worktree'):
            self.topic()
        self.assertEqual(self.host.opened, [])


class Plain(Base):
    """AGENT_TEMP is set in a patched environment, and the user environment read is patched off."""
    NAME = 'plain-261010-120000-a1'

    def setUp(self):
        Base.setUp(self)
        self.temp = os.path.join(self.h.root, 'agent-temp')
        self.folder = os.path.join(self.temp, start.PLAIN_FOLDER)
        self.sub = os.path.join(self.folder, self.NAME)
        self.env({'AGENT_TEMP': self.temp})

    def env(self, environ):
        for p in (mock.patch.dict(os.environ, environ), mock.patch.object(start.kuser, 'user_env', return_value=None)):
            p.start()
            self.addCleanup(p.stop)

    def plain(self, plan=False, account='1'):
        return '\n'.join(start.plain(self.h.settings, self.host, account, plan))

    def refused(self, msg, **kw):
        with self.assertRaises(S.LaunchError) as c:
            self.plain(**kw)
        self.assertIn(msg, str(c.exception))
        self.assertEqual(self.host.opened, [])
        return c.exception

    def test_a_real_run_makes_its_scratch_folder_and_opens_a_plain_window_there(self):
        out = self.plain()
        self.assertTrue(os.path.isdir(self.sub))
        text, = self.host.opened
        self.assertNotIn('--agent', text)
        self.assertEqual(role_of(text), window.PLAIN)
        self.assertIn("--remote-control '%s' -n '%s' " % (self.NAME, self.NAME), text)
        self.assertIn('Set-Location %s' % window.q(self.folder), text)
        self.assertIn('Put the files you make in %s' % self.sub, text)
        self.assertIn("stop --name '%s'" % self.NAME, out)

    def test_plan_writes_nothing_and_with_no_folder_opens_no_script(self):
        out = self.plain(plan=True)
        self.assertIn('Would make %s and %s' % (self.folder, self.sub), out)
        self.assertNotIn('Would open', out)
        os.makedirs(self.folder)
        self.assertIn('Would open a new window running:', self.plain(plan=True))
        self.assertFalse(os.path.exists(self.sub))
        self.assertEqual(self.host.opened, [])

    def test_an_untrusted_account_is_refused_before_anything_is_made(self):
        fakes.trust(self.h.accounts['1'][0])
        cfg = os.path.join(self.h.accounts['1'][0], '.claude.json')
        with open(cfg, 'rb') as f:
            before = f.read()
        e = self.refused('account 1 does not trust %s' % self.folder)
        self.assertIn('have the kit write it once: %s (a dry run; add --apply)' % start.plain_trust_cmd('1'), str(e))
        self.assertIn('machine_setup.py" --plain-trust 1', start.plain_trust_cmd('1'))
        self.refused('account 1 does not trust', plan=True)
        self.assertFalse(os.path.exists(self.temp))
        with open(cfg, 'rb') as f:
            self.assertEqual(f.read(), before)

    def test_auto_or_no_account_is_refused(self):
        for account in ('auto', '', None):
            self.refused('must be an account number', account=account)

    def test_no_agent_temp_is_refused(self):
        self.env({'AGENT_TEMP': ''})
        self.refused('AGENT_TEMP is not set')

    def test_a_live_session_of_the_name_is_refused(self):
        self.host.procs = [session(4242, self.NAME, agent='x')]
        self.refused('wait a second')
        self.assertFalse(os.path.exists(self.sub))

    def test_a_window_that_fails_removes_its_scratch_folder_only(self):
        with mock.patch.object(self.host, 'open_window', side_effect=OSError('no window')):
            e = self.refused('OSError: no window')
        self.assertFalse(os.path.exists(self.sub))
        self.assertTrue(os.path.isdir(self.folder))
        self.assertIn('Launch failed; removed %s' % self.sub, e.lines)

    def test_an_account_not_signed_in_is_refused_before_anything_is_made(self):
        self.signed_out('2')
        self.refused('not signed in', account='2')
        self.assertFalse(os.path.exists(self.temp))


if __name__ == '__main__':
    unittest.main()
