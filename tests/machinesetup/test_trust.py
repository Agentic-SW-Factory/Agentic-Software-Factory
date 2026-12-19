"""The --plain-trust mode (kitlib.machinesetup.trust; docs/machine-setup.md "Plain-session trust"):
one account's .claude.json gains projects[<plain folder>].hasTrustDialogAccepted = true. Every case
runs in a temp home (tests/launcher/fakes.Home, the launcher config patched to it), AGENT_TEMP set
in a patched environment and the user environment read off: no real home or .claude.json is read.
"""
import contextlib
import io
import json
import os
import sys
import unittest
from unittest import mock

from kitlib import machinesetup as M
from kitlib.config import user as kuser
from kitlib.launcher import accounts
from kitlib.launcher import settings as lsettings
from kitlib.launcher import start
from kitlib.machinesetup import settings as msettings
from kitlib.machinesetup import trust
from tests.launcher import fakes

KIT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOOLS = os.path.join(KIT, 'tools')


class Base(unittest.TestCase):

    def setUp(self):
        self.h = fakes.Home(self, accounts=('1', '2'), signed_out=('2',), trusted=False)
        self.temp = os.path.join(self.h.root, 'agent-temp')
        self.folder = os.path.join(self.temp, start.PLAIN_FOLDER)
        self.key = self.folder.replace(os.sep, '/')
        self.env({'AGENT_TEMP': self.temp})
        p = mock.patch.object(trust.lsettings, 'load', self.load)
        p.start()
        self.addCleanup(p.stop)
        self.cfg = os.path.join(self.h.accounts['1'][0], '.claude.json')
        self.old = {'numStartups': 4, 'projects': {'Q:/repo': {'hasTrustDialogAccepted': True, 'allowedTools': []}},
                    'userID': 'fixture'}
        self.write(self.cfg, self.old)

    def env(self, environ):
        for p in (mock.patch.dict(os.environ, environ), mock.patch.object(kuser, 'user_env', return_value=None)):
            p.start()
            self.addCleanup(p.stop)

    def load(self, home=None):
        self.assertEqual(home, self.h.root)
        return self.h.settings

    def write(self, path, data, indent=2):
        with open(path, 'wb') as f:
            f.write((json.dumps(data, indent=indent) + '\n').encode('utf-8'))

    def raw(self, path=None):
        with open(path or self.cfg, 'rb') as f:
            return f.read()

    def run_mode(self, account='1', apply=False):
        return M.run_trust(trust.TrustContext(account, KIT, self.h.root), apply=apply)

    def trusted(self, config_dir=None):
        return accounts.folder_trusted(config_dir or self.h.accounts['1'][0], self.folder, self.h.root)


class Survey(Base):

    def test_a_dry_run_plans_the_one_key_and_writes_nothing(self):
        before = self.raw()
        code, lines = self.run_mode()
        text = '\n'.join(lines)
        self.assertEqual(code, M.EXIT_OK, text)
        self.assertIn('plain-trust: DRY RUN', text)
        self.assertIn('projects["%s"].hasTrustDialogAccepted = true' % self.key, text)
        self.assertIn('backed up first', text)
        self.assertNotIn('.bak', text)                          # no backup name, nor restore line, before one is made
        self.assertIn('close every session on account 1 first', text)
        self.assertIn(start.plain_trust_cmd('1'), text)
        self.assertNotIn('fixture', text)                       # the file's other content is never printed
        self.assertEqual(self.raw(), before)
        self.assertFalse(self.trusted())

    def test_apply_sets_the_key_keeps_the_rest_and_backs_up(self):
        before = self.raw()
        code, lines = self.run_mode(apply=True)
        self.assertEqual(code, M.EXIT_OK, '\n'.join(lines))
        want = dict(self.old, projects=dict(self.old['projects'], **{self.key: {'hasTrustDialogAccepted': True}}))
        self.assertEqual(self.raw(), (json.dumps(want, indent=2) + '\n').encode('utf-8'))
        baks = [n for n in os.listdir(os.path.dirname(self.cfg)) if n.endswith('-plain-trust.bak')]
        self.assertEqual(len(baks), 1, baks)
        self.assertEqual(self.raw(os.path.join(os.path.dirname(self.cfg), baks[0])), before)
        bak = os.path.join(os.path.dirname(self.cfg), baks[0])
        self.assertIn('  backup: %s' % bak, lines)                # named once it is written
        self.assertIn('  restore: copy "%s" over "%s"' % (bak, self.cfg), lines)
        self.assertIn('plain-trust: made 1 change(s); a second run reports nothing to do', lines)
        self.assertTrue(self.trusted())
        code, lines = self.run_mode(apply=True)
        self.assertEqual(code, M.EXIT_OK)
        self.assertIn('plain-trust: nothing to do', lines)

    def test_a_key_set_between_the_survey_and_the_write_is_no_change(self):
        plan = trust.survey(trust.TrustContext('1', KIT, self.h.root))
        self.write(self.cfg, dict(self.old, projects=dict(self.old['projects'], **{self.key: {'hasTrustDialogAccepted': True}})))
        before = self.raw()
        with mock.patch.object(trust, 'survey', return_value=plan):
            code, lines = self.run_mode(apply=True)
        text = '\n'.join(lines)
        self.assertEqual(code, M.EXIT_OK, text)
        self.assertNotIn('made 1 change(s)', text)
        self.assertNotIn('done:', text)
        self.assertNotIn('restore:', text)
        self.assertIn('plain-trust: nothing to do', lines)
        self.assertEqual(self.raw(), before)
        self.assertEqual([n for n in os.listdir(os.path.dirname(self.cfg)) if n.endswith('.bak')], [])

    def test_a_write_stopped_before_the_backup_names_no_restore(self):
        plan = trust.survey(trust.TrustContext('1', KIT, self.h.root))
        with open(self.cfg, 'w') as f:
            f.write('{not json')
        with mock.patch.object(trust, 'survey', return_value=plan):
            code, lines = self.run_mode(apply=True)
        text = '\n'.join(lines)
        self.assertEqual(code, M.EXIT_REFUSED, text)
        self.assertIn('plain-trust: STOPPED at', text)
        self.assertNotIn('restore:', text)
        self.assertEqual([n for n in os.listdir(os.path.dirname(self.cfg)) if n.endswith('.bak')], [])

    def test_the_default_account_writes_the_homes_file(self):
        default = os.path.join(self.h.root, '.claude')
        os.makedirs(default)
        fakes.sign_in(default)
        self.h.settings = lsettings.Settings(dict(self.h.obj, accounts={'9': [default]}), self.h.root)
        home_cfg = os.path.join(self.h.root, '.claude.json')
        self.write(home_cfg, {'projects': {}})
        cfg = self.raw()
        code, lines = self.run_mode(account='9', apply=True)
        self.assertEqual(code, M.EXIT_OK, '\n'.join(lines))
        self.assertTrue(self.trusted(default))
        self.assertEqual(self.raw(), cfg)
        self.assertFalse(os.path.exists(os.path.join(default, '.claude.json')))

    def test_a_file_rewritten_after_the_survey_gets_the_key_on_its_new_content(self):
        plan = trust.survey(trust.TrustContext('1', KIT, self.h.root))
        self.write(self.cfg, dict(self.old, numStartups=5))
        change, = plan.changes
        change.do()
        with open(self.cfg, encoding='utf-8') as f:
            got = json.load(f)
        self.assertEqual(got['numStartups'], 5)
        self.assertIs(got['projects'][self.key]['hasTrustDialogAccepted'], True)

    def test_a_key_the_read_back_does_not_find_stops_with_the_restore_line(self):
        def clobbered(path, raw, new, bak):
            with open(bak, 'xb') as f:
                f.write(raw)

        with mock.patch.object(msettings, '_write', clobbered):
            code, lines = self.run_mode(apply=True)
        text = '\n'.join(lines)
        self.assertEqual(code, M.EXIT_REFUSED, text)
        self.assertIn("account 1's .claude.json lost the key", text)
        self.assertIn('restore: copy "', text)
        self.assertFalse(self.trusted())


class Refusals(Base):

    def refused(self, msg, account='1'):
        before = self.raw()
        code, lines = self.run_mode(account=account, apply=True)
        text = '\n'.join(lines)
        self.assertEqual(code, M.EXIT_REFUSED, text)
        self.assertIn(msg, text)
        self.assertIn('plain-trust: nothing changed', lines)
        self.assertEqual(self.raw(), before)

    def test_an_account_not_a_number_not_listed_or_not_signed_in(self):
        self.refused('must be an account number', account='auto')
        self.refused('account 7 is not in launcher.accounts', account='7')
        self.refused('Account 2 is not signed in', account='2')

    def test_no_agent_temp(self):
        self.env({'AGENT_TEMP': ''})
        self.refused('AGENT_TEMP is not set')

    def test_no_file_not_json_or_projects_not_an_object(self):
        os.remove(self.cfg)
        code, lines = self.run_mode(apply=True)
        self.assertEqual(code, M.EXIT_REFUSED)
        self.assertIn('open %s once under account 1' % msettings.host_name(), '\n'.join(lines))
        self.assertFalse(os.path.exists(self.cfg))
        with open(self.cfg, 'w') as f:
            f.write('{not json')
        self.refused('cannot be read as a JSON object')
        self.write(self.cfg, [1])
        self.refused('cannot be read as a JSON object')
        self.write(self.cfg, {'projects': []})
        self.refused('is not an object')

    def test_a_layout_the_kit_does_not_write_is_refused(self):
        fakes.trust(self.h.accounts['1'][0])                   # one line: json.dumps with no indent
        self.refused('not laid out as the kit writes JSON')

    def test_not_a_kit_checkout(self):
        code, lines = M.run_trust(trust.TrustContext('1', self.h.root, self.h.root), apply=True)
        self.assertEqual(code, M.EXIT_REFUSED)
        self.assertIn('is not a kit checkout', '\n'.join(lines))


class Arguments(unittest.TestCase):
    """tools/machine_setup.py --plain-trust: its own options only, the rest usage."""

    def main(self, argv):
        sys.path.insert(0, TOOLS)
        self.addCleanup(sys.path.remove, TOOLS)
        import machine_setup
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(M, 'run_trust', return_value=(0, [])) as run:
            code = machine_setup.main(argv)
        return code, err.getvalue(), run

    def test_it_runs_its_mode(self):
        home = os.path.join(KIT, 'no-such-home')
        code, _err, run = self.main(['--plain-trust', '3', '--kit', KIT, '--home', home, '--apply'])
        self.assertEqual(code, 0)
        ctx = run.call_args[0][0]
        self.assertEqual((ctx.account, ctx.kit, ctx.home), ('3', os.path.abspath(KIT), os.path.abspath(home)))
        self.assertTrue(run.call_args[1]['apply'])

    def test_another_option_is_usage(self):
        for extra in (['--config-dir', 'X'], ['--owner-email', 'a@b.c'], ['--agent-temp', 'X']):
            code, err, run = self.main(['--plain-trust', '1', '--kit', KIT] + extra)
            self.assertEqual(code, M.EXIT_USAGE, extra)
            self.assertIn('does not go with --plain-trust', err)
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
