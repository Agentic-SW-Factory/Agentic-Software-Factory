"""The landing's merged-tip check (Lander.merged_check, docs/gate-landing.md "Landing" step 4):
an integration branch that merged reviewed siblings with sync_base.py carries one
`Merged-reviewed: <branch> <tip>` trailer per merge, and each such tip lands only as its own
landing would on review."""
import os
import unittest
from unittest import mock

import kitlib.config as kconfig
from kitlib import gate as G
from kitlib.landing import lander as land
from kitlib.landing import verdicts
from kitlib.records import verdict_entry
from tests.gate import fixtures
from tests.gitfixture import fixture_env
from tests.home import temp_home
from tests.landing.test_land_store import StoreLandCase, pulled
from tests.landing.test_land_strict import STRICT, StrictCase

INTEG = 'kit/integ'
COAUTHOR = 'Co-Authored-By: Claude Test Model <noreply@anthropic.com>'


class MergedTipCase(StrictCase):
    # one step that always runs, so a landing that gets past its checks is gated and pushed
    GATE = {'steps': [{'name': 'unit', 'always': True, 'cmd': fixtures.RED_AWARE,
                       'pass': '^ok$'}]}

    def setUp(self):
        StrictCase.setUp(self)
        self.wt, self.start = self.branch('integ', {'src/i.py': 'i\n'})

    def merge_in(self, tip, value, wt=None):
        """Merge `tip` into kit/integ as sync_base.py would (a merge commit), its last paragraph
        `value` as the Merged-reviewed trailer (None: no trailer); the new kit/integ tip."""
        wt = wt or self.wt
        msg = 'Merge %s\n\n%s' % (tip[:10], COAUTHOR)
        if value is not None:
            msg += '\nMerged-reviewed: %s' % value
        self.repo.git('merge', '-q', '--no-ff', '-m', msg, tip, cwd=wt)
        return self.repo.head(wt)

    def checked(self, tip):
        """Lander.merged_check alone, for kit/integ at `tip` against self.main."""
        lander = land.Lander(self.repo.root, INTEG, self.main, tip, git_env=self.env,
                             book_kw=self.book_kw, log_dir=self.logs)
        lander.expect_main = self.main
        lander.cfg = kconfig.load_at(self.repo.root, self.main)     # as Lander.follow reads it
        return lander.merged_check()


class Lands(MergedTipCase):
    # StoreLandCase's ref store, so the landing's closes can be read back
    KIT = StoreLandCase.KIT
    STORE = StoreLandCase.STORE
    backend, seed, stems = StoreLandCase.backend, StoreLandCase.seed, StoreLandCase.stems

    def setUp(self):
        patch = mock.patch.dict(os.environ, fixture_env(), clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.home = temp_home(self)
        MergedTipCase.setUp(self)

    def sibling(self, name, path, rid):
        """kit/<name> with one commit adding `path`, its message closing record `rid`: its tip."""
        wt = self.repo.worktree(name)
        self.repo.write(path, '%s\n' % name, root=wt)
        return self.repo.commit('work on %s\n\nCloses: %s\n\n%s\n' % (name, rid, COAUTHOR), path,
                                cwd=wt)

    def test_an_integration_of_reviewed_siblings_lands_and_an_unreviewed_one_is_refused(self):
        self.seed(pulled('A', by='kit/a', scope=['src/a.py']),
                  pulled('B', by='kit/b', scope=['src/b.py']),
                  pulled('I', by=INTEG, scope=['src/i.py']), pulled('KEEP', by='main'))
        a = self.sibling('a', 'src/a.py', 'A')
        b = self.sibling('b', 'src/b.py', 'B')
        self.queue('kit/a', a)
        self.merge_in(a, 'kit/a %s' % a)
        tip = self.merge_in(b, 'kit/b %s' % b)
        self.queue(INTEG, tip)
        _, out, _ = self.land_it(INTEG, tip)
        self.assert_refused(out, '%s: it merged kit/b at %s (Merged-reviewed), and that tip does '
                                 'not land: it lands only with a queued verdict' % (INTEG, b[:10]))
        self.queue('kit/b', b)
        _, out, _ = self.land_it(INTEG, tip)
        self.assertEqual(out.code, G.OK, out.lines)
        self.assertEqual(self.remote_main(), out.merge)
        # each sibling's own Closes line, on a commit behind a merge's second parent, closes its
        # record (at_landing.close_landed reads `tip --not base`, merges included)
        self.assertEqual(self.stems(), ['KEEP'], out.lines)


class Refused(MergedTipCase):
    def test_a_trailer_that_names_no_merged_parent_is_refused(self):
        _, a = self.branch('a', {'src/a.py': 'a\n'})
        _, b = self.branch('b', {'src/b.py': 'b\n'})
        self.queue('kit/a', a)
        self.queue('kit/b', b)
        good = self.merge_in(a, 'kit/a %s' % a)
        self.assertIsNone(self.checked(good))
        # a commit it did not merge (its first parent's), no sha, a short sha, a third word
        for value in ('kit/a %s' % a, 'kit/b', 'kit/b %s' % b[:10], 'kit/b %s extra' % b):
            with self.subTest(value=value):
                self.repo.git('reset', '-q', '--hard', good, cwd=self.wt)
                tip = self.merge_in(b, value)
                why = self.checked(tip)
                self.assertIsNotNone(why)
                self.assertIn('%s: commit %s has the trailer `Merged-reviewed: %s`, which names '
                              'no commit it merged' % (INTEG, tip[:10], value), why)
        # On a commit that merged nothing, the trailer names no parent it could have merged.
        self.repo.git('reset', '-q', '--hard', good, cwd=self.wt)
        self.repo.write('src/j.py', 'j\n', root=self.wt)
        self.repo.git('add', '--', 'src/j.py', cwd=self.wt)
        self.repo.git('commit', '-q', '-m', 'by hand\n\n%s\nMerged-reviewed: kit/a %s'
                      % (COAUTHOR, a), cwd=self.wt)
        why = self.checked(self.repo.head(self.wt))
        self.assertIsNotNone(why)
        self.assertIn('which names no commit it merged', why)

    def test_a_verdict_marked_failed_is_refused(self):
        _, a = self.branch('a', {'src/a.py': 'a\n'})
        self.queue('kit/a', a)
        tip = self.merge_in(a, 'kit/a %s' % a)
        self.assertTrue(verdicts.mark_failed(self.common(), 'kit/a', 'red gate', tip=a))
        why = self.checked(tip)
        self.assertIn('it merged kit/a at %s' % a[:10], why)
        self.assertIn('its verdict entry is marked failed (red gate)', why)

    def test_a_strict_sibling_reviewed_below_the_strong_tier_is_refused(self):
        # Medium on sonnet lands a plain branch; a sibling changing a strict path is judged as
        # its own strict landing would be, so the tier rule holds whatever the risk
        _, s = self.branch('s', {STRICT: 'x = 1\n'})
        self.queue('kit/s', s, risk='Medium', reviewer_model='sonnet')
        why = self.checked(self.merge_in(s, 'kit/s %s' % s))
        self.assertIsNotNone(why)
        self.assertIn('it merged kit/s at %s' % s[:10], why)
        self.assertIn('the reviewer ran on sonnet, not a strong-tier model', why)
        _, p = self.branch('p', {'src/p.py': 'p\n'})
        self.queue('kit/p', p, risk='Medium', reviewer_model='sonnet')
        self.repo.git('reset', '-q', '--hard', self.start, cwd=self.wt)
        self.assertIsNone(self.checked(self.merge_in(p, 'kit/p %s' % p)))


class Passes(MergedTipCase):
    def test_no_trailer_reads_no_queue(self):
        _, a = self.branch('a', {'src/a.py': 'a\n'})
        tip = self.merge_in(a, None)
        self.assertIsNone(self.checked(tip))

    def test_a_sibling_already_in_the_base_needs_no_verdict(self):
        _, a = self.branch('a', {'src/a.py': 'a\n'})
        tip = self.merge_in(a, 'kit/a %s' % a)
        self.assertIsNotNone(self.checked(tip))
        self.repo.git('merge', '-q', '--no-ff', '-m', 'land kit/a', a)
        self.main = self.repo.head()
        self.assertIsNone(self.checked(tip))

    def test_a_sibling_reviewed_again_after_an_earlier_merge_passes(self):
        wt_a, a1 = self.branch('a', {'src/a.py': 'a\n'})
        self.queue('kit/a', a1)
        self.merge_in(a1, 'kit/a %s' % a1)
        self.repo.write('src/a.py', 'a2\n', root=wt_a)
        a2 = self.repo.commit('more on a', 'src/a.py', cwd=wt_a)
        tip = self.merge_in(a2, 'kit/a %s' % a2)
        why = self.checked(tip)         # the queue holds a1's verdict: a2 is not reviewed
        self.assertIn('it merged kit/a at %s' % a2[:10], why)
        self.queue('kit/a', a2)         # a1's merge passes as an ancestor of the reviewed a2
        self.assertIsNone(self.checked(tip))

    def test_a_sibling_whose_verdict_was_carried_after_an_earlier_merge_passes(self):
        wt_a, a1 = self.branch('a', {'src/a.py': 'a\n'})
        self.queue('kit/a', a1)
        self.merge_in(a1, 'kit/a %s' % a1)
        self.on_main({'m.py': 'm\n'})
        self.repo.git('merge', '-q', '--no-edit', 'main', cwd=wt_a)
        a2 = self.repo.head(wt_a)
        verdicts.carry(self.common(), self.repo.root, 'kit/a', self.main)
        entry, why = verdict_entry.queued_at(self.common(), 'kit/a', a2)
        self.assertIsNone(why)
        self.assertEqual(entry[verdict_entry.CARRIED]['from'], a1)
        tip = self.merge_in(a2, 'kit/a %s' % a2)
        # a2 passes on the carry, checked again against the base; a1 as its ancestor
        self.assertIsNone(self.checked(tip))


if __name__ == '__main__':
    unittest.main()
