"""Design before source (docs/guard-rules.md `design-first`): in a linked worktree, a source write the review level
holds (`"repo".review` of the main checkout: at `all` any, at `architecture` one that creates a source file, at `none`
none) passes only when a record the branch holds pulled carries a design approval (`design_by`) whose
`## Design` is still the text approved, by a reviewer other than the agent writing (opener.record_approval). The
records alone decide: the guard reads the store on every such write, with no cache, no transcript and no file in the
git dir. A branch that holds a design pull (`design:`) is held until it claims the scope. A test or a doc write is not
held, and neither is the coordinator's own session."""
import json
import os
import types
import unittest
from unittest import mock

import kitlib.config as kconfig
from kitlib.guard import context, design_first
from kitlib.backlog import opener
from kitlib.guard.design_first import DESIGN_FIRST_INSTEAD, DESIGN_PULL_INSTEAD, STORE_UNREAD_INSTEAD

from tests import gitfixture
from . import world as W
from .claudehost import decide
from .world import event

RULE = 'design-first'
AID = 'a1b2c3d4e5f60718a'                   # the analyst who reviewed the design
BUILDER = 'a0335183081908f5a'               # world.event's subagent id


class Case(unittest.TestCase):
    LEVEL = 'all'                           # the main checkout's "repo".review; None: unset

    def setUp(self):
        self.w = W.World({'repo': dict({'name': 'demo'}, **({'review': self.LEVEL} if self.LEVEL else {}))})
        self.addCleanup(self.w.cleanup)
        self.git_dir = os.path.join(self.w.main, '.git', 'worktrees', 'wt')
        self.w.approve_wt = False               # the world's worktree comes approved
        os.makedirs(self.git_dir)
        os.makedirs(os.path.join(self.w.wt, 'pkg'))
        with open(os.path.join(self.w.wt, 'pkg', 'old.py'), 'w', encoding='utf-8') as f:
            f.write('x = 1\n')
        self.seen = []

    def designs(self, rows, why=None):
        """opener.branch_designs mocked to give `(rows, why)` for the world's worktree and branch."""
        def read(root, branch):
            self.seen.append((root, branch))
            return rows, why
        return mock.patch.object(opener, 'branch_designs', read)

    def write(self, *parts, env=None, sub=True):
        ev = event('Write', {'file_path': os.path.join(self.w.wt, *parts), 'content': 'x'}, self.w.wt, sub)
        return decide(ev, self.w.ctx(environ=env or {}))

    def refused(self, d, why=None):
        self.assertIsNotNone(d)
        self.assertEqual((d.verdict, d.rule, d.instead), ('deny', RULE, DESIGN_FIRST_INSTEAD), d.reason)
        if why:
            self.assertIn(why, d.reason)

    def passed(self, d):
        self.assertIsNone(d, d and d.reason)


class DesignFirst(Case):

    def test_a_record_approval_lets_a_source_write_through_and_writes_nothing(self):
        before = sorted(os.listdir(self.git_dir))
        with self.designs([('BAR', False, None, False), ('FOO', False, AID, True)]):
            for parts in (('pkg', 'new.py'), ('pkg', 'old.py'), ('pkg', 'new.py')):
                self.passed(self.write(*parts))
        self.assertEqual(self.seen, [(self.w.wt, 'kit/wt')] * 3)      # read on every write: no cache
        self.assertEqual(sorted(os.listdir(self.git_dir)), before)

    def test_a_branch_with_no_pulled_record_is_refused(self):
        with self.designs([]):
            self.refused(self.write('pkg', 'new.py'), 'it holds no pulled record; a source write needs one '
                                                      '(`backlog.py pull <ID> --design`)')
        self.assertIn('`backlog.py pull <ID> --design`', DESIGN_FIRST_INSTEAD)

    def test_a_pulled_record_with_no_approval_is_refused(self):
        with self.designs([('BAR', False, None, False), ('FOO', False, None, True)]):
            self.refused(self.write('pkg', 'old.py'), 'no record it holds (BAR, FOO) carries an approved design')

    def test_an_unreadable_store_is_refused_as_what_it_is(self):
        """Never worded as a missing approval: the guard could not read one."""
        with self.designs(None, 'no live store'):
            d = self.write('pkg', 'new.py')
        self.assertEqual((d.verdict, d.rule, d.instead), ('deny', RULE, STORE_UNREAD_INSTEAD), d.reason)
        self.assertIn('the guard cannot tell whether the branch kit/wt', d.reason)
        self.assertIn('the backlog store cannot be read (no live store)', d.reason)
        self.assertNotIn('has no approved design review', d.reason)

    def test_a_leftover_pointer_and_pass_record_pass_nothing(self):
        """The files the guard once read: nothing reads them now."""
        for name, text in (('kit-design-review', AID), ('kit-design-pass', '{"reviewer": "%s", "branch": '
                                                                          '"kit/wt"}' % AID)):
            with open(os.path.join(self.git_dir, name), 'w', encoding='utf-8') as f:
                f.write(text)
        with self.designs([('FOO', False, None, False)]):
            self.refused(self.write('pkg', 'new.py'))

    def test_a_detached_head_is_refused_though_its_branch_has_an_approval(self):
        W.World.approve(self.git_dir, 'kit/wt')
        self.passed(self.write('pkg', 'new.py'))
        self.w.git.current_branch = lambda cwd: ('', None)
        self.refused(self.write('pkg', 'new.py'), 'its HEAD is detached')
        del self.w.git.current_branch

    def test_a_design_pull_holds_source_until_the_branch_claims_it(self):
        with self.designs([('FOO', True, None, False), ('BAR', False, AID, True)]):
            d = self.write('pkg', 'new.py')
            self.assertEqual((d.verdict, d.rule, d.instead), ('deny', RULE, DESIGN_PULL_INSTEAD % 'FOO'), d.reason)
            self.assertIn('holds FOO as a design pull', d.reason)
            self.passed(self.write('tests', 'test_new.py'))
        self.assertEqual(self.seen, [(self.w.wt, 'kit/wt')])

    def test_a_stale_design_section_is_refused(self):
        with self.designs([('BAR', False, AID, True), ('FOO', False, AID, False)]):
            self.refused(self.write('pkg', 'new.py'), 'the `## Design` of FOO is not the design its review approved')

    def test_a_record_approved_by_the_writing_agent_is_refused(self):
        """No agent approves its own design."""
        with self.designs([('BAR', False, AID, True), ('FOO', False, BUILDER, True)]):
            self.refused(self.write('pkg', 'new.py'),
                         'the design review of FOO (`design_by`) is %s, the agent writing' % BUILDER)

    def test_a_test_or_a_doc_is_written_before_it(self):
        with self.designs([]):
            for parts in (('tests', 'test_new.py'), ('pkg', 'test_old.py'), ('src', 'test', 'X.java'),
                          ('README.md',), ('docs', 'guide.txt')):
                self.passed(self.write(*parts))
        self.assertEqual(self.seen, [])

    def test_a_content_path_the_main_checkouts_docs_only_names_is_written_before_it(self):
        """Its "gate".docs_only globs are the content paths; code, config and reuse_never paths under them are
        source, judged on the path the filesystem opens (a stream suffix or a trailing dot dropped)."""
        with open(os.path.join(self.w.main, '.kit.json'), 'w', encoding='utf-8') as f:
            json.dump({'repo': {'name': 'demo', 'review': 'all'}, 'landing': {'reuse_never': ['video/locked/*']},
                       'gate': {'steps': [{'name': 'scrub', 'always': True, 'cmd': ['x']}],
                                'docs_only': {'globs': ['video/*/*'], 'steps': ['scrub']}}}, f)
        with self.designs([]):
            self.passed(self.write('video', 'a', 'short.json'))
            self.refused(self.write('pkg', 'short.json'))
            # a trailing dot opens `run.bat` on Windows only; on Linux `run.bat.` is a name of its own
            for name in ('assemble.py', 'run.sh::$DATA', 'App.csproj') + (('run.bat.',) if os.name == 'nt' else ()):
                with self.subTest(name):
                    self.refused(self.write('video', 'a', name))
            self.refused(self.write('video', 'locked', 'short.json'))
            # the path as named counts too: on Linux `new.md:x.py` is a file of its own, not new.md's stream
            for parts in (('pkg', 'new.md:x.py'), ('docs:x', 'evil.py'), ('video', 'a', 'short.json:x.py')):
                with self.subTest(parts):
                    self.refused(self.write(*parts))

    def test_interpreter_code_is_not_judged_a_write_of_its_folder_but_real_writes_are(self):
        t, wt, kit = W.fwd(self.w.temp), W.fwd(self.w.wt), W.fwd(self.w.kit_dir)
        wait = ('cd %s && for i in $(seq 1 55); do [ -f %s/mod2.log ] && grep -qE "BUILD (SUCCESSFUL|FAILED)" %s/mod2.log '
                '&& break; python -c "import time;time.sleep(10)"; done; grep -E "FAILED|BUILD|tests completed" '
                '%s/mod1.log %s/mod2.log' % (wt, t, t, t, t))
        passes = [W.bash(c, self.w.wt, sub=True) for c in (
            wait, 'python -c "import time;time.sleep(10)"', 'python - <<EOF\nprint(1)\nEOF', 'node -e "1"', 'ruby -e 1',
            'perl -e 1', 'ls | xargs python -c "print(1)"', 'python %s/gen.py' % t, 'bash %s/wait.sh' % t)]
        passes += [W.ps("python %s/gen.py ''" % t, self.w.wt, sub=True),
                   W.ps("Start-Process python -ArgumentList '%s/gen.py' -WorkingDirectory '%s'" % (t, wt), self.w.main,
                        sub=True),
                   W.ps("python %s/tools/backlog.py -C '%s' show x -m ''" % (kit, wt), self.w.main, sub=True)]
        with self.designs([]):
            for ev in passes:
                with self.subTest(ev['tool_input']['command']):
                    self.passed(decide(ev, self.w.ctx()))
            for c in ('echo x > pkg.py', 'tar -xf %s/a.tar' % t, 'ls | xargs sed -i s/a/b/',
                      'ls | xargs perl -pi -e s/a/b/', 'ls | xargs ruby -i -e 1', 'ls | xargs node -e 1'):
                with self.subTest(c):
                    self.refused(decide(W.bash(c, self.w.wt, sub=True), self.w.ctx()))

    def test_a_coordinator_session_passes_and_a_topic_session_is_held(self):
        with self.designs([]):
            self.passed(self.write('pkg', 'new.py', env={context.ROLE_ENV: 'coordinator'}, sub=False))
            self.refused(self.write('pkg', 'new.py', env={context.ROLE_ENV: 'topic'}, sub=False))

    def test_a_doc_path_that_links_out_of_the_worktree_is_source(self):
        os.makedirs(os.path.join(self.w.wt, 'docs'))
        try:
            import _winapi
            _winapi.CreateJunction(self.w.temp, os.path.join(self.w.wt, 'docs', 'ext'))
        except (ImportError, AttributeError, OSError):
            try:
                os.symlink(self.w.temp, os.path.join(self.w.wt, 'docs', 'ext'), target_is_directory=True)
            except (OSError, NotImplementedError) as e:
                self.skipTest('no junction or symlink: %s' % e)
        with self.designs([]):
            self.refused(self.write('docs', 'ext', 'x.md'))


class Architecture(Case):
    """A `.kit.json` that does not set the key: only a write that creates a source file is held."""
    LEVEL = None

    def test_a_new_source_file_is_held_and_nothing_else(self):
        with self.designs([]):
            for parts in (('pkg', 'old.py'), ('art', 'a.jpg'), ('art', 'b.glb'), ('pkg', 'data.json'),
                          ('tests', 'test_new.py'), ('art', 'Blender', 'scene.py')):
                with self.subTest(parts):
                    self.passed(self.write(*parts))
            self.passed(decide(W.bash('mkdir -p pkg/sub', self.w.wt, sub=True), self.w.ctx()))
            self.assertEqual(self.seen, [])             # the store is not read for them
            self.refused(self.write('pkg', 'new.py'))
            self.refused(self.write('art', 'blender', 'lib.js'))
            self.refused(decide(W.bash('mv pkg/old.py pkg/new.py', self.w.wt, sub=True), self.w.ctx()))
        with self.designs([('FOO', False, AID, True)]):
            self.passed(self.write('pkg', 'new.py'))

    def test_a_design_pull_holds_only_new_source(self):
        with self.designs([('FOO', True, None, False)]):
            self.passed(self.write('pkg', 'old.py'))
            self.assertEqual(self.write('pkg', 'new.py').instead, DESIGN_PULL_INSTEAD % 'FOO')

    def test_the_worktrees_own_config_and_a_broken_one_lower_nothing(self):
        with open(os.path.join(self.w.wt, '.kit.json'), 'w', encoding='utf-8') as f:
            json.dump({'repo': {'name': 'demo', 'review': 'none'}}, f)
        with self.designs([]):
            self.refused(self.write('pkg', 'new.py'))
            with open(os.path.join(self.w.main, '.kit.json'), 'w', encoding='utf-8') as f:
                f.write('{')
            self.refused(self.write('pkg', 'old.py'))       # judged as `all`


class NoReview(Case):
    LEVEL = 'none'

    def test_new_source_passes_and_the_store_is_not_read(self):
        with self.designs(None, 'no live store'):
            self.passed(self.write('pkg', 'new.py'))
        self.assertEqual(self.seen, [])


class Level(unittest.TestCase):
    """design_first.level: the main checkout's config, or its HEAD's when the file is gone."""

    def setUp(self):
        self.repo = gitfixture.TempRepo()
        self.addCleanup(self.repo.cleanup)

    def level(self, cfg=None):
        ctx = types.SimpleNamespace(main_top=lambda _p: self.repo.root,
                                    config=cfg or (lambda _p: kconfig.load(self.repo.root)))
        return design_first.level(ctx, self.repo.path('x.py'))

    def test_a_deleted_file_keeps_the_level_until_main_drops_it(self):
        self.assertEqual(self.level(), 'none')
        path = self.repo.write('.kit.json', '{"repo": {"name": "demo", "review": "all"}}')
        self.repo.commit('config', '.kit.json')
        os.remove(path)
        self.assertEqual(self.level(), 'all')
        self.repo.commit('no config', '.kit.json')
        self.assertEqual(self.level(), 'none')

    def test_what_cannot_be_read_is_all(self):
        self.assertEqual(self.level(lambda _p: None), 'all')    # no main checkout, or a broken file
        with mock.patch.object(kconfig, 'load_at', side_effect=kconfig.ConfigError('no HEAD')):
            self.assertEqual(self.level(), 'all')


if __name__ == '__main__':
    unittest.main()
