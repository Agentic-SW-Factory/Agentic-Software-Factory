"""sync_base.py --base <a reviewed sibling> (docs/sync-base.md "A reviewed sibling"): a branch
whose verdict is queued at exactly its local tip is merged with no fetch, always as a merge commit,
which carries `Merged-reviewed: <branch> <tip>`; any other sibling is judged by the remote rule as
before, so an unpushed unreviewed one is refused."""
import unittest

from kitlib import syncbase
from kitlib.commit import checks as kcommit
from kitlib.landing import verdicts
from tests.syncbase.test_sync import SyncCase

SIB = 'kit/sib'


class ReviewedSibling(SyncCase):

    def sibling(self, rel='docs/sib.md', text='sib\n'):
        """A branch kit/sib off master with one commit, never pushed, and a branch `integ` at
        master checked out; kit/sib's tip."""
        self.git('switch', '-q', '-c', SIB)
        tip = self.add_commit(rel, text, 'sibling work')
        self.git('switch', '-q', '-c', 'integ', self.BASE)
        return tip

    def queue(self, tip, branch=SIB):
        entry = {'branch': branch, 'tip': tip, 'verdict': 'LAND', 'risk': 'Low',
                 'reviewer': 'reviewer', 'reviewer_model': 'opus', 'reviewer_id': 'agent-r1',
                 'author': 'Kit Test / worker', 'range': '%s..%s' % (self.BASE, tip[:10]),
                 'session': 'coord-1', 'records': ['EX-1']}
        verdicts.add(self.r.common_dir(), entry)

    def test_a_reviewed_sibling_merges_unpushed_as_a_merge_commit_with_its_trailer(self):
        tip = self.sibling()
        main = self.git('rev-parse', self.BASE)
        self.queue(tip)
        done = self.sync(tip, base=SIB)
        self.assertEqual(done.code, syncbase.OK, self.out(done))
        self.assertIn('note      %s is reviewed at %s' % (SIB, tip[:7]), self.out(done))
        self.assertEqual(self.git('log', '-1', '--format=%P').split(), [main, tip])  # not an ff
        self.assertEqual(self.git('log', '-1', '--format=%(trailers:key=Merged-reviewed,valueonly)'),
                         '%s %s' % (SIB, tip))
        self.assertEqual(self.git('log', '-1', '--format=%(trailers:key=Co-Authored-By,valueonly)'),
                         'Claude %s <noreply@anthropic.com>' % self.MODEL)

    def test_an_unreviewed_unpushed_sibling_is_refused_by_the_remote_rule(self):
        tip = self.sibling()
        head = self.head()
        done = self.sync(tip, base=SIB)
        self.assertEqual(done.code, syncbase.FAILED, self.out(done))
        self.assertIn('refused: could not fetch origin %s' % SIB, self.out(done))
        self.assertNotIn('is reviewed at', self.out(done))
        self.assertFalse(self.merged(tip))
        self.assertEqual(self.head(), head)

    def test_a_verdict_at_another_tip_is_no_review_of_this_one(self):
        old = self.sibling()
        self.queue(old)
        self.git('switch', '-q', SIB)
        tip = self.add_commit('docs/sib2.md', 'more\n', 'more sibling work')
        self.git('switch', '-q', 'integ')
        head = self.head()
        for target in (tip, old):           # the verdict's tip, or the tip it no longer names
            with self.subTest(target=target[:7]):
                done = self.sync(target, base=SIB)
                self.assertEqual(done.code, syncbase.FAILED, self.out(done))
                self.assertIn('refused: could not fetch origin %s' % SIB, self.out(done))
                self.assertEqual(self.head(), head)

    def test_a_conflict_leaves_the_reviewed_marker_for_commit_py(self):
        tip = self.sibling('docs/rows.md', 'A | one, sibling wording\nB | two\n')
        self.write('docs/rows.md', 'A | one, integration wording\nB | two\n')
        self.commit_all('integration edit')
        self.queue(tip)
        done = self.sync(tip, base=SIB)
        self.assertEqual(done.code, syncbase.FAILED, self.out(done))
        self.assertIn('CONFLICTS (1)', self.out(done))
        self.assertEqual(kcommit.synced_reviewed(self.repo, tip, self.BASE, self.BASE), SIB)

    def test_the_base_itself_is_never_a_sibling(self):
        main = self.git('rev-parse', self.BASE)
        self.queue(main, branch=self.BASE)
        self.assertEqual(syncbase.reviewed_sibling(self.repo, self.BASE, main, self.BASE,
                                                   self.BASE),
                         '%s is the base, not a sibling' % self.BASE)
        tip = self.sibling()
        self.assertIsNotNone(syncbase.reviewed_sibling(self.repo, SIB, tip, self.BASE, self.BASE))
        self.queue(tip)
        self.assertIsNone(syncbase.reviewed_sibling(self.repo, SIB, tip, self.BASE, self.BASE))


class StagingOn(ReviewedSibling):
    """With a staging branch the work base is `staging`, not master: master is still never a
    sibling, whatever verdict names it, and a real sibling still merges."""
    CONFIG = dict(SyncCase.CONFIG, staging={'branch': 'staging'})

    def test_main_is_never_a_sibling_and_a_real_sibling_still_merges(self):
        pushed = self.head()
        self.git('branch', 'staging', pushed)
        self.git('push', '-q', 'origin', 'staging')
        unpushed = self.add_commit('docs/m.md', 'm\n', 'unpushed main work')    # on master
        self.queue(unpushed, branch=self.BASE)
        self.assertEqual(syncbase.reviewed_sibling(self.repo, self.BASE, unpushed, 'staging',
                                                   self.BASE),
                         '%s is the base, not a sibling' % self.BASE)
        self.git('switch', '-q', '-c', 'integ', pushed)
        done = self.sync(unpushed, base=self.BASE)
        self.assertNotEqual(done.code, syncbase.OK, self.out(done))
        self.assertNotIn('is reviewed at', self.out(done))
        self.assertFalse(self.merged(unpushed))
        self.assertEqual(self.head(), pushed)
        self.git('switch', '-q', '-c', SIB, pushed)
        tip = self.add_commit('docs/sib.md', 'sib\n', 'sibling work')
        self.git('switch', '-q', 'integ')
        self.queue(tip)
        done = self.sync(tip, base=SIB)
        self.assertEqual(done.code, syncbase.OK, self.out(done))
        self.assertIn('note      %s is reviewed at %s' % (SIB, tip[:7]), self.out(done))
        self.assertEqual(self.git('log', '-1', '--format=%(trailers:key=Merged-reviewed,valueonly)'),
                         '%s %s' % (SIB, tip))


if __name__ == '__main__':
    unittest.main()
