"""kitlib.landing.checks and the verdict a landing needs (docs/gate-landing.md "Landing" step 4): a branch
that changes no strict path lands without a verdict when the base's review level asks for none
(docs/gate-landing-policy.md "Which changes need a review"), and otherwise only with one queued at its tip
(kitlib.landing.verdicts) from a reviewer who is not its author; an entry that is there is always
judged; any reviewer model counts below High risk (the tier rule is the strict paths' and High
risk's, test_review_tier), a carried verdict is checked again against the base, and each branch of a batch
is judged on its own. Anything unreadable refuses (fail closed)."""
import json
import os
import unittest

from kitlib import config as kconfig
from kitlib import gate as G
from kitlib.gate import runner
from kitlib.landing import lander as land
from kitlib.landing import verdicts
from kitlib.records import gate_ok, verdict_entry
from tests.landing import test_land_strict
from tests.landing.test_land_submit import SubmitCase

StrictCase = test_land_strict.StrictCase
BRANCH = test_land_strict.BRANCH
PLAIN = {'src/a.py': 'a\n'}             # no strict path of the base's list; a new source file
EDIT = {'README.md': 'edited\n'}        # needs no review with "repo".review unset
MAP = 'docs/map.json'
NEW_CLASS = 'class Old:\n    pass\n\n\nclass Fresh:\n    pass\n'


class VerdictCase(StrictCase):
    def plain(self, name='feature', files=None):
        return self.branch(name, dict(files or PLAIN))

    def lands(self, branch, tip):
        lander, out, said = self.land_it(branch, tip)
        self.assertEqual(out.code, G.OK, out.lines)
        self.assertEqual(self.remote_main(), out.merge)
        self.assertFalse(lander.full or lander.fresh)
        self.assertEqual([l for l in said if l.startswith('STRICT')], [])
        return lander, out


class WhoNeedsAVerdict(VerdictCase):
    """Lander.verdict_check with nothing queued, by the level the BASE's `.kit.json` sets."""

    def level(self, level):
        repo = {'review': level} if level else {}
        self.on_main({'.kit.json': json.dumps({'gate': self.GATE, 'repo': repo, 'modules': {'map': MAP}})},
                     'level %s' % level)

    def judged(self, tips):
        """`(why, the branches it lets by unreviewed)` for {branch: tip} on main as it is."""
        lander = land.Lander(self.repo.root, list(tips), self.main, list(tips.values()), git_env=self.env)
        lander.expect_main = self.main
        lander.cfg = kconfig.load_at(self.repo.root, self.main)     # as Lander.follow reads it
        return lander.verdict_check(), lander.unreviewed

    def test_each_level_judges_each_change(self):
        self.on_main({'src/old.py': 'class Old:\n    pass\n', MAP: '{"modules": {}}\n'})
        need = {'edit': ({'src/old.py': 'class Old:\n    x = 1\n', 'README.md': 'new\n'}, None),
                'art': ({'art/blender/scene.py': 'x = 1\n', 'art/a.glb': 'g\n'}, None),
                'test': ({'tests/test_a.py': 'class TestA:\n    pass\n'}, None),
                'file': (PLAIN, 'it adds src/a.py'),
                'class': ({'src/old.py': NEW_CLASS}, 'it adds src/old.py:Fresh'),
                'map': ({MAP: '{"modules": {}, "test_sources": ["*"]}\n', 'src/b.py': 'b\n'},
                        'it adds src/b.py and changes the module map %s' % MAP)}
        tips = {name: self.branch(name, files)[1] for name, (files, _why) in need.items()}
        for level in (None, 'architecture', 'none', 'all'):
            self.level(level)
            for name, (_files, at_architecture) in need.items():
                with self.subTest(level=level, change=name):
                    want = {'none': None, 'all': '"repo".review is all'}.get(level, at_architecture)
                    b = 'kit/' + name
                    self.assertEqual(self.judged({b: tips[name]}), (None, [b]) if want is None else (
                        '%s: %s: it needs a review: %s' % (b, verdict_entry.NONE_QUEUED, want), []))

    def test_a_base_with_no_config_needs_none_and_a_branch_never_sets_its_own_level(self):
        _, off = self.branch('off', {'.kit.json': '{"repo": {"review": "none"}}\n', 'src/a.py': 'a\n'})
        self.assertIn('it needs a review: it adds src/a.py', self.judged({'kit/off': off})[0])
        os.remove(self.repo.path('.kit.json'))
        self.main = self.repo.commit('no config', '.kit.json')
        _, tip = self.plain(files={'src/a.py': 'a\n', 'art/a.jpg': 'j\n', 'README.md': 'r\n'})
        _, on = self.branch('on', {'.kit.json': '{"repo": {"review": "all"}}\n', 'src/b.py': 'b\n'})
        self.assertEqual(self.judged({BRANCH: tip, 'kit/on': on}), (None, [BRANCH, 'kit/on']))

    def test_a_base_whose_map_cannot_be_used_refuses(self):
        self.level(None)
        _, tip = self.plain()
        self.assertIn('%s: whether it needs a review cannot be told: the module map the base names cannot '
                      'be used: ' % BRANCH, self.judged({BRANCH: tip})[0])


class AnEntryIsAlwaysJudged(VerdictCase):
    """A branch that needs no review is refused on an entry that does not let it land."""

    def plain(self, name='feature', files=None):
        return VerdictCase.plain(self, name, files or EDIT)

    def test_a_verdict_given_at_another_tip_is_refused(self):
        wt, old = self.plain()
        self.queue(BRANCH, old)
        self.repo.write('b.txt', 'b\n', root=wt)
        tip = self.repo.commit('more', 'b.txt', cwd=wt)
        _, out, _ = self.land_it(BRANCH, tip)
        self.assert_refused(out, '%s: the verdict was given at %s, and the branch is at %s'
                            % (BRANCH, old[:10], tip[:10]), 'tools/verdict.py carry')

    def test_a_verdict_whose_reviewer_is_the_author_is_refused(self):
        _, tip = self.plain()
        self.queue(BRANCH, tip, author='Kit Test / strong-worker agent-r1')
        _, out, _ = self.land_it(BRANCH, tip)
        self.assert_refused(out, '%s: the reviewer agent-r1 (pm-kit:reviewer) is its author'
                            % BRANCH)
        self.queue(BRANCH, tip, reviewer='pm-kit:strong-worker', reviewer_id='agent-r2')
        _, out, _ = self.land_it(BRANCH, tip)
        self.assert_refused(out, 'the reviewer agent-r2 (pm-kit:strong-worker) is its author')

    def test_an_entry_marked_failed_is_refused(self):
        _, tip = self.plain()
        self.queue(BRANCH, tip)
        verdicts.mark_failed(self.common(), BRANCH, 'red gate', tip=tip)
        _, out, _ = self.land_it(BRANCH, tip)
        self.assert_refused(out, '%s: its verdict entry is marked failed (red gate)' % BRANCH)

    def test_an_entry_that_cannot_be_used_is_refused(self):
        _, tip = self.plain()
        self.queue_by_hand(BRANCH, tip, 'author')
        _, out, _ = self.land_it(BRANCH, tip)
        self.assert_refused(out, '%s: its verdict entry cannot be used' % BRANCH, 'lacks author')


class AnyReviewerModel(VerdictCase):
    """The tier rule (a strong-tier reviewer) is the strict paths' and High risk's alone: a plain
    Medium branch lands with a review on any model by a reviewer who did not write it."""

    def lands_on(self, model):
        _, tip = self.plain()
        self.queue(BRANCH, tip, risk='Medium', reviewer_model=model,
                   author='Kit Test / strong-worker')
        lander, _ = self.lands(BRANCH, tip)
        self.assertIsNone(lander.strict_review)

    def test_a_sonnet_verdict_lands_a_strong_worker_build(self):
        self.lands_on('sonnet')

    def test_a_haiku_verdict_lands_a_strong_worker_build(self):
        self.lands_on('haiku')

    def test_a_full_model_id_below_the_strong_tier_lands_it(self):
        self.lands_on('claude-sonnet-4-6')


class CarriedVerdict(VerdictCase):
    def synced(self):
        """kit/feature reviewed and queued, then main moved and was merged in: (wt, reviewed,
        the merge)."""
        wt, reviewed = self.plain()
        self.queue(BRANCH, reviewed)
        self.on_main({'m.py': 'm\n'})
        self.repo.git('merge', '-q', '--no-edit', 'main', cwd=wt)
        return wt, reviewed, self.repo.head(wt)

    def test_a_carried_verdict_lands(self):
        _, _, tip = self.synced()
        verdicts.carry(self.common(), self.repo.root, BRANCH, self.main)
        lander, _ = self.lands(BRANCH, tip)
        self.assertIsNone(lander.strict_carry)

    def test_a_stored_carry_that_does_not_hold_is_refused(self):
        wt, reviewed, _ = self.synced()
        self.repo.write('b.py', 'b\n', root=wt)
        tip = self.repo.commit('own work after the sync', 'b.py', cwd=wt)
        # facts no check would give: a carry record written past kitlib.landing.carry
        fake = {'from': reviewed, 'merges': [tip], 'main': self.main, 'diff': '0' * 64}
        verdicts.carry(self.common(), self.repo.root, BRANCH, self.main,
                       checker=lambda *a: (dict(fake), None))
        _, out, _ = self.land_it(BRANCH, tip)
        self.assert_refused(out, '%s: the verdict was given at %s and carried to %s, but the carry '
                            'does not hold against main %s' % (BRANCH, reviewed[:10], tip[:10],
                                                               self.main[:10]),
                            'review and queue the tip')


class Batch(VerdictCase):
    def two(self):
        _, a = self.plain('a', {'src/a.py': 'a\n'})
        _, b = self.plain('b', {'src/b.py': 'b\n'})
        return a, b

    def test_a_batch_with_a_branch_lacking_a_verdict_is_refused_naming_it(self):
        a, b = self.two()
        self.queue('kit/a', a)
        _, out, _ = self.land_it(['kit/a', 'kit/b'], [a, b])
        self.assert_refused(out, 'kit/b: it lands only with a queued verdict', 'none is queued',
                            'it needs a review: it adds src/b.py')
        self.assertNotIn('kit/a:', out.lines[0])

    def test_a_reviewed_branch_and_one_that_needs_none_land_together(self):
        a, _ = self.two()
        _, c = self.plain('c', EDIT)
        self.queue('kit/a', a)
        _, out, said = self.land_it(['kit/a', 'kit/c'], [a, c])
        self.assertEqual(out.code, G.OK, out.lines)
        self.assertEqual(self.remote_main(), out.merge)
        self.assertEqual([l for l in said if l.startswith('REVIEW ')],
                         ['REVIEW kit/c %s: none needed ("repo".review architecture)' % c])
        self.assertFalse([l for l in out.lines if l.startswith('WARNING: ')], out.lines)


class NoReviewAndNoChecks(SubmitCase):
    """A fresh repository: no `.kit.json`, no strict list, and no stack the gate can detect."""
    GATE = None
    GATE_TIPS = REVIEW_TIPS = False     # the branch gate's own record, and no verdict

    def test_it_submits_and_lands_with_a_warning(self):
        os.remove(self.repo.path('.kit.json'))
        self.main = self.repo.commit('no config', '.kit.json')
        self.repo.git('push', '-q', 'origin', 'main')
        art = 'handoff/body_look_local/round3/'
        wt, tip = self.branch('feature', {art + 'look.jpg': 'j\n', art + 'body.glb': 'g\n',
                                          art + 'README.md': 'r\n', art + 'build_look.py': 'x = 1\n'})
        gated = runner.branch_gate(wt, book_kw=self.book_kw, log_dir=self.logs)
        self.assertEqual((gated.code, gated.verdict), (G.OK, runner.NO_CHECKS), gated.lines)
        self.assertFalse(gate_ok.read(wt, tip)[0]['full'])
        sent, detach = self.submit([BRANCH], [tip], reviewed_by=[], expect_main=self.main)
        self.assertEqual(sent.code, G.OK, sent.lines)
        line = 'REVIEW %s %s: none needed ("repo".review none)' % (BRANCH, tip)
        self.assertEqual(sent.lines[0], line)
        said = []
        out = self.lander(BRANCH, self.main, tip, say=said.append, submitted=self.restored(
            sent, detach, [BRANCH], [tip], expect_main=self.main)).run()
        self.assertEqual(out.code, G.OK, out.lines)
        self.assertEqual(self.remote_main(), out.merge)
        self.assertIn(line, said)
        self.assertEqual([l for l in out.lines if 'no review' in l], [
            'WARNING: %s landed with no review and no checks: give this repository a gate ("gate" in '
            '.kit.json)' % BRANCH])


if __name__ == '__main__':
    unittest.main()
