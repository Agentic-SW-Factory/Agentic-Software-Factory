"""hosts.claude.adapter.claude_host's credentials reads: login_of and LOGIN (kitlib.launcher.accounts
reaches them through kitlib.host.registry.host_module); trusted_of, the folder-trust read of
.claude.json; its transcript lookup by session name."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from hosts.claude.adapter import claude_host as H
from tests.platforms import windows_only

LATER_MS = 2000086400000


def oauth(**fields):
    login = {'accessToken': 'x', 'refreshToken': 'y', 'expiresAt': 1, 'refreshTokenExpiresAt': LATER_MS}
    login.update(fields)
    return {'claudeAiOauth': login}


class LoginOf(unittest.TestCase):
    def test_no_login_object_is_none(self):
        for data in (None, [], {}, {'mcpOAuth': {}}, {'claudeAiOauth': 'x'}):
            self.assertIsNone(H.login_of(data), data)

    def test_a_live_login_is_held_with_its_end_as_stored_even_with_its_access_token_expired(self):
        self.assertEqual(H.login_of(oauth()), (True, LATER_MS))
        self.assertEqual(H.login_of(oauth(refreshTokenExpiresAt=None)), (True, None))

    def test_the_file_written_at_the_time_limit_and_login_ended_are_not_held(self):
        for fields in ({'refreshToken': ''}, {'expiresAt': 0}, {'loginEnded': True},
                       {'refreshToken': '', 'expiresAt': 0}):
            self.assertEqual(H.login_of(oauth(**fields))[0], False, fields)

    def test_the_sign_in_command(self):
        self.assertEqual(H.LOGIN, 'claude auth login')


class TrustedOf(unittest.TestCase):
    """A folder is trusted when it, or a folder above it, has hasTrustDialogAccepted true."""

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix='kit-trust-'))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.repo = os.path.join(self.root, 'repo')
        self.sub = os.path.join(self.repo, '.claude', 'worktrees', 'topic')
        os.makedirs(self.sub)

    def data(self, key, **entry):
        entry.setdefault('hasTrustDialogAccepted', True)
        return {'projects': {key.replace(os.sep, '/'): entry}}

    def test_the_folder_itself_and_a_folder_under_it(self):
        data = self.data(self.repo)
        self.assertTrue(H.trusted_of(data, self.repo))
        self.assertTrue(H.trusted_of(data, self.sub))

    def test_a_sibling_or_a_parent_of_the_trusted_folder_is_not(self):
        data = self.data(self.repo)
        self.assertFalse(H.trusted_of(data, os.path.join(self.root, 'other')))
        self.assertFalse(H.trusted_of(data, self.root))
        self.assertFalse(H.trusted_of(data, self.repo + 'x'))

    def test_only_true_accepts(self):
        for value in (False, None, 'true', 1):
            self.assertFalse(H.trusted_of(self.data(self.repo, hasTrustDialogAccepted=value), self.repo), value)
        self.assertFalse(H.trusted_of({'projects': {self.repo: 'x'}}, self.repo))

    def test_no_projects_is_untrusted(self):
        for data in (None, [], {}, {'projects': []}, {'projects': {'': {'hasTrustDialogAccepted': True}}}):
            self.assertFalse(H.trusted_of(data, self.repo), data)

    @windows_only('Windows paths are case-insensitive, and either slash names the same folder')
    def test_case_and_slash_forms_match(self):
        data = {'projects': {self.repo.upper().replace(os.sep, '/'): {'hasTrustDialogAccepted': True}}}
        self.assertTrue(H.trusted_of(data, self.repo.lower()))
        self.assertTrue(H.trusted_of(data, self.sub))


def title(name):
    return json.dumps({'type': 'custom-title', 'customTitle': name}) + '\n'


FILLER = json.dumps({'type': 'user', 'text': 'x' * 40}) + '\n'


class SessionTitles(unittest.TestCase):
    """A main transcript in a temporary project folder; the title cache cleared around each test."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(os.path.join(self.root, 'proj'))
        self.path = os.path.normcase(os.path.realpath(os.path.join(self.root, 'proj', 'sid.jsonl')))
        patch = mock.patch.dict(H._TITLES, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, text, mode='a'):
        with open(self.path, mode, encoding='utf-8', newline='\n') as f:
            f.write(text)

    def test_a_resumed_renamed_transcript_is_found_under_each_name_it_recorded(self):
        self.write(title('pm-a1') + FILLER * 5 + title('pm-session') + FILLER + title('Project Manager'))
        os.utime(self.path, (1000, 1000))
        for name in ('pm-a1', 'pm-session', 'Project Manager'):
            self.assertEqual(H.newest_transcript(name, [self.root]), 1000, name)
        self.assertIsNone(H.newest_transcript('pm-a2', [self.root]))

    def test_a_title_split_across_reads_and_one_reads_before_the_end_are_found(self):
        self.write(FILLER + title('far') + FILLER * 20 + title('split') + FILLER * 20)
        with mock.patch.object(H, 'CHUNK', len(FILLER) + 7):     # cuts every line, 'far' many reads back
            self.assertEqual(H.session_titles(self.path), {'far', 'split'})
        self.assertEqual(H._TITLES[self.path][0], os.path.getsize(self.path))

    def test_a_line_not_yet_ended_counts_once_it_is_and_an_appended_title_is_seen(self):
        line = title('late')
        self.write(title('first') + line[:10])
        self.assertEqual(H.session_titles(self.path), {'first'})
        self.assertEqual(H._TITLES[self.path][0], len(title('first')))
        self.write(line[10:])
        self.assertEqual(H.session_titles(self.path), {'first', 'late'})
        self.write(FILLER + title('renamed'))
        self.assertEqual(H.session_titles(self.path), {'first', 'late', 'renamed'})

    def test_an_unchanged_file_is_not_read_again(self):
        self.write(title('n') + FILLER)
        H.session_titles(self.path)
        cached = H._TITLES[self.path]
        self.assertEqual(H.session_titles(self.path), {'n'})
        self.assertIs(H._TITLES[self.path], cached)            # no read made, nothing stored again

    def test_a_read_failing_after_a_good_one_keeps_the_titles_read(self):
        self.write(title('n'))
        H.session_titles(self.path)
        cached = H._TITLES[self.path]
        with mock.patch('builtins.open', side_effect=OSError('locked')):
            self.assertEqual(H.session_titles(self.path), {'n'})
        self.assertIs(H._TITLES[self.path], cached)

    def test_a_shrunk_file_is_read_again_from_its_start(self):
        self.write(title('old') + FILLER * 3)
        self.assertEqual(H.session_titles(self.path), {'old'})
        self.write(title('new'), mode='w')
        self.assertEqual(H.session_titles(self.path), {'new'})

    def test_an_unreadable_file_has_no_titles_and_caches_nothing(self):
        self.assertEqual(H.session_titles(self.path), frozenset())
        self.assertNotIn(self.path, H._TITLES)


if __name__ == '__main__':
    unittest.main()
