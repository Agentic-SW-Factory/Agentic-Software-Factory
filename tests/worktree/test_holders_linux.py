"""Worktree holders on Linux (docs/worktree-remove.md "Classify"): holders.blockers, cwd_holders
and describe, and classify.process_cwds,
read from /proc (kitlib.platform.linux.paths.process_paths). blockers no longer fails open: a
process of this user using the tree is HELD, one of this user that cannot be read is UNREAD, and
no /proc (or an empty one, or one that does not list this process) is NOT_SEARCHED, each a refusal;
it is empty only when every process of this user was read and none uses the tree.

The classes but Live run on every platform against a fake /proc: a folder tree with one folder per
pid (comm, stat, status, fd/, maps, task/) whose links (cwd, root, exe, fd/*) come from a table
(paths._link) and whose folder owners come from another (paths._owner), holding this process
(paths._pid), with NAME patched to 'linux'. Live starts real
processes and runs on Linux only."""
import errno
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import kitlib.platform
from kitlib.platform.linux import paths
from kitlib.worktree import classify, holders
from tests.platforms import posix_only

ME, OTHER, ROOT = 1000, 1001, 0
SELF = 4242                     # the pid of the scan's own process (paths._pid)
TOP = os.path.abspath(os.sep)   # where it stands: / as this host spells it
MNT, OTHER_MNT = 'mnt:[4026531841]', 'mnt:[4026532999]'     # mount namespaces (ns/mnt links)
# PID namespaces (ns/pid links): the first one's inode is fixed (PROC_PID_INIT_INO, since Linux
# 3.8); any other is a container's (a WSL2 distro shows one such as INNER_PID)
INIT_PID, INNER_PID = 'pid:[4026531836]', 'pid:[4026532219]'
PROC_OPTIONS = 'rw,nosuid,nodev,noexec,relatime'
# the / of the fake mount table: the root of the drive the temp trees are on (/ on Linux)
FS_TOP = os.path.splitdrive(os.path.realpath(tempfile.gettempdir()))[0] + os.sep
DISK = '8:1'                    # the device of the file system mounted at FS_TOP


def escape(path):
    """`path` escaped as the kernel escapes a mountinfo path."""
    return path.replace('\\', '\\134').replace(' ', '\\040')


def inside(path):
    """Where `path` (under FS_TOP) is inside the file system mounted at FS_TOP: /a/b."""
    return '/' + os.path.relpath(path, FS_TOP).replace(os.sep, '/')


class FakeProc(object):
    """A fake /proc in a temp folder, holding this process (SELF) until clear(). add() makes one
    process; links and folder owners are tables, the real user is its status file. SELF's
    mountinfo shows the fake /proc mounted with mount() options (PROC_OPTIONS at first), and its
    PID namespace is the first (INIT_PID)."""

    def __init__(self, case):
        self.root = tempfile.mkdtemp(prefix='kit-fake-proc-')
        case.addCleanup(shutil.rmtree, self.root, True)
        self.links, self.owners = {}, {}
        for patch in (mock.patch.object(kitlib.platform, 'NAME', 'linux'),
                      mock.patch.object(paths, 'PROC', self.root),
                      mock.patch.object(paths, '_uid', lambda: ME),
                      mock.patch.object(paths, '_pid', lambda: SELF),
                      mock.patch.object(paths, '_owner', self.owner),
                      mock.patch.object(paths, '_link', self.link)):
            patch.start()
            case.addCleanup(patch.stop)
        self.reset()

    def clear(self):
        """No process at all, this one included."""
        shutil.rmtree(self.root)
        os.makedirs(self.root)
        self.links.clear()
        self.owners.clear()

    def reset(self):
        """Only this process, standing at TOP."""
        self.clear()
        self.add(SELF, cwd=TOP, comm='kit-test')
        self.links[os.path.join(self.root, str(SELF), 'ns', 'pid')] = INIT_PID
        self.mount(PROC_OPTIONS)

    def mount(self, options, fstype='proc', point=None, more=(), top=FS_TOP):
        """SELF's mountinfo: `top` (FS_TOP: / as the temp trees are spelt) on ext4, then `more`
        mounts (device, root inside its file system, mount point), then the fake /proc (or
        `point`) of `fstype` mounted with superblock `options` (a tuple: one mount each), every
        path escaped as the kernel escapes one."""
        point = self.root if point is None else point
        with open(os.path.join(self.root, str(SELF), 'mountinfo'), 'w', newline='\n') as f:
            f.write('21 1 %s / %s rw,relatime shared:1 - ext4 /dev/sda1 rw\n' % (DISK, escape(top)))
            for n, (device, root, where) in enumerate(more):
                f.write('%d 21 %s %s %s rw,relatime shared:1 - ext4 /dev/sdx rw\n'
                        % (30 + n, device, escape(root), escape(where)))
            for n, each in enumerate((options,) if isinstance(options, str) else options):
                f.write('%d 21 0:21 / %s rw,nosuid,nodev,noexec,relatime shared:12 - %s proc %s\n'
                        % (22 + n * 100, escape(point), fstype, each))

    def owner(self, folder):
        got = self.owners.get(folder)
        if got is None:
            raise FileNotFoundError(errno.ENOENT, 'no such process', folder)
        if isinstance(got, BaseException):
            raise got
        return got

    def link(self, path):
        got = self.links.get(path)
        if got is None:
            raise FileNotFoundError(errno.ENOENT, 'no such link', path)
        if isinstance(got, BaseException):
            raise got
        return got

    def _links(self, folder, cwd, root, exe, fds, maps):
        os.makedirs(os.path.join(folder, 'fd'))
        for kind, value in (('cwd', cwd), ('root', root), ('exe', exe)):
            if value is not None:
                self.links[os.path.join(folder, kind)] = value
        for n, value in enumerate(fds):
            open(os.path.join(folder, 'fd', str(n)), 'w').close()
            self.links[os.path.join(folder, 'fd', str(n))] = value
        with open(os.path.join(folder, 'maps'), 'w', newline='\n') as f:
            for path in maps:
                f.write('7f0000000000-7f0000001000 r--p 00000000 08:01 123      %s\n' % path)

    def stat(self, pid, comm='python3', state='S', ppid=1, flags=0, start=0):
        """Write the stat of process `pid`, up to its `start` (clock ticks after boot, field 22)."""
        with open(os.path.join(self.root, str(pid), 'stat'), 'w') as f:
            f.write('%d (%s) %s %d 1 1 0 -1 %d%s %d' % (pid, comm, state, ppid, flags, ' 0' * 12, start))

    def add(self, pid, cwd='/', uid=ME, comm='python3', state='S', root='/', exe='/usr/bin/python3',
            fds=(), maps=(), owner=None, status=True, tasks=None, mnt=MNT, ppid=1, flags=0,
            cgroup=None, start=0):
        """Process `pid` of real user `uid` (its status; a tuple gives the real, effective, saved
        and file system users), whose /proc folder `owner` owns (the effective user when None, as
        Linux 7.0 shows even a not-dumpable one's). status=False writes no Uid line.
        A link value of None leaves that link out (it reads ENOENT); an exception is raised when it
        is read. `mnt` is its mount namespace link. `ppid` and `flags` go into its stat (and
        status); `cgroup`, a cgroup file's text, None for none. `tasks` {tid: {'cwd':, 'root':,
        'exe':, 'fds':, 'maps':}} are its other threads."""
        folder = os.path.join(self.root, str(pid))
        uids = (uid,) * 4 if isinstance(uid, int) else uid
        self._links(folder, cwd, root, exe, fds, maps)
        if mnt is not None:
            self.links[os.path.join(folder, 'ns', 'mnt')] = mnt
        with open(os.path.join(folder, 'comm'), 'w') as f:
            f.write(comm + '\n')
        self.stat(pid, comm, state, ppid, flags, start)
        with open(os.path.join(folder, 'status'), 'w', newline='\n') as f:
            f.write('Name:\t%s\nState:\t%s\nPPid:\t%d\n' % (comm, state, ppid))
            if status:
                f.write('Uid:\t%d\t%d\t%d\t%d\n' % uids)
        if cgroup is not None:
            with open(os.path.join(folder, 'cgroup'), 'w', newline='\n') as f:
                f.write(cgroup)
        self.owners[folder] = uids[1] if owner is None else owner
        os.makedirs(os.path.join(folder, 'task', str(pid)))
        for tid, links in (tasks or {}).items():
            self._links(os.path.join(folder, 'task', str(tid)), links.get('cwd', '/'),
                        links.get('root', '/'), links.get('exe', exe), links.get('fds', ()),
                        links.get('maps', ()))
            if links.get('mnt', MNT) is not None:
                self.links[os.path.join(folder, 'task', str(tid), 'ns', 'mnt')] = links.get('mnt', MNT)
        return folder


# why_not_free's caps: a red CI run keeps the last 30 lines of a trace
MOUNTS_SHOWN, UNREAD_SHOWN = 4, 8


def _said(read):
    """What `read()` gives, or the errno name of what it raised; '?' for None or no errno."""
    try:
        got = read()
    except (OSError, ValueError, IndexError) as e:
        got = errno.errorcode.get(getattr(e, 'errno', None))
    return '?' if got is None else got


def _uids(folder):
    return _said(lambda: '/'.join(str(n) for n in paths._status_uid(folder)))


def _unusable(folder, mine):
    """The first thing process_paths could not read of the process of `folder`. None when that scan
    does not count it as unread: read in full, ended, another user's, or this login's own."""
    me = paths._uid()
    whose = paths._whose(folder, me)
    if whose == paths.UNKNOWN:
        return 'its users cannot be read'
    if whose != paths.MINE:
        return None
    same = paths._same_mounts(folder, mine)
    if same is None or (same is paths.DENIED and paths._login_process(folder, me)):
        return None
    if same:
        got = paths._process(folder, int(os.path.basename(folder)), paths.KINDS, mine)
        if got is None or got[1]:
            return None
    if _said(lambda: paths._state(folder)) in paths.EXITED:
        return 'a thread of it (its leader ended)'
    space = _said(lambda: paths._link(os.path.join(folder, 'ns', 'mnt')))
    if space != mine:
        return 'ns/mnt %s' % ('another mount namespace' if space.startswith('mnt:') else space)
    for kind in paths.KINDS:
        got = _said(lambda: len(list(paths._paths(folder, (kind,)))))
        if not isinstance(got, int):
            return '%s %s' % (kind, got)
    return 'a thread of it'


def _stat(pid):
    """The stat fields of process `pid` from the third (state) on: its name, the second, may hold
    spaces and parentheses."""
    with open(os.path.join(paths.PROC, str(pid), 'stat'), 'rb') as f:
        return f.read().rsplit(b')', 1)[-1].split()


def _age(pid):
    """How long ago process `pid` started, in whole seconds."""
    with open(os.path.join(paths.PROC, 'uptime'), 'rb') as f:
        up = float(f.read().split()[0])
    return '%d s' % (up - int(_stat(pid)[19]) / os.sysconf('SC_CLK_TCK'))


def _ancestor(pid):
    """'yes' when process `pid` is a parent, at any distance, of this one, else 'no'."""
    at = paths._pid()
    while at > 1:
        at = int(_stat(at)[1])
        if at == pid:
            return 'yes'
    return 'no'


def _reason(pid, name, mine):
    """One line: what could not be read of an unread process, and what _whose and _login_process
    decide by. No path it has open, no environment and no command line: a CI log is public."""
    folder = os.path.join(paths.PROC, str(pid))
    if not os.path.isdir(folder):
        return '  reason   pid %d %s  ended since' % (pid, name)
    flags, parent = paths._flags(folder), paths._ppid(folder)
    above = '?' if parent is None else '%d uids %s' % (
        parent, _uids(os.path.join(paths.PROC, str(parent))))
    return ('  reason   pid %d %s  %s; uids %s; cgroup %s; exec since fork %s; parent %s; age %s; '
            'ancestor %s') % (
        pid, name, _unusable(folder, mine) or 'can be read now', _uids(folder),
        _said(lambda: paths._cgroup(folder)),
        '?' if flags is None else 'no' if flags & paths.PF_FORKNOEXEC else 'yes',
        above, _said(lambda: _age(pid)), _said(lambda: _ancestor(pid)))


def _mount_lines(text, tree):
    """One line for the mount that holds `tree`, then one for each mount that aliases it. A mount
    aliases the tree when paths.aliased says so of a table with only it and the holding mount."""
    table = [(m, line) for line in text.splitlines() for m in paths.parse_mountinfo(line)]
    holding = [n for n, (_m, line) in enumerate(table) if not paths.aliased(line, tree)]
    if not holding:
        return ['  mounts   no mount holds the tree']
    best = max(holding, key=lambda n: (len(table[n][0].point), n))
    others = [n for n in range(len(table)) if n != best and paths.aliased(
        '\n'.join(table[k][1] for k in sorted((n, best))), tree)]
    out = ['  mounts   %s %s on %s (%s) %s' % (*table[n][0], what)
           for n, what in [(best, 'holds the tree')] + [(n, 'aliases it')
                                                        for n in others[:MOUNTS_SHOWN]]]
    more = len(others) - MOUNTS_SHOWN
    return out + (['  mounts   and %d more' % more] if more > 0 else [])


def why_not_free(tree, why):
    """The message for a tree that should be free and is not (`why`: holders.blockers' answer):
    holders.describe, then the mounts that alias it, then a reason for each unread process."""
    out = holders.describe(tree, why)
    try:
        scan = paths.process_paths()
        mine = paths._link(os.path.join(paths.PROC, str(paths._pid()), 'ns', 'mnt'))
    except OSError as e:
        return '\n'.join(out + ['  reason   a second scan failed: %s' % e])
    real, added = os.path.realpath(tree), []
    if paths.aliased(scan.mounts, real):
        added += _mount_lines(scan.mounts, real)
    added += [_reason(pid, name, mine) for pid, name in sorted(scan.unread)[:UNREAD_SHOWN]]
    if len(scan.unread) > UNREAD_SHOWN:
        added.append('  reason   and %d more' % (len(scan.unread) - UNREAD_SHOWN))
    return '\n'.join(out + (added or ['  reason   a second scan found nothing unread or aliased']))


class Base(unittest.TestCase):
    def setUp(self):
        self.tree = tempfile.mkdtemp(prefix='kit-held-tree-')
        self.addCleanup(shutil.rmtree, self.tree, True)
        self.real = os.path.realpath(self.tree)
        self.sub = os.path.join(self.real, 'sub')
        os.makedirs(self.sub)
        self.proc = FakeProc(self)
        self.whole = os.path.abspath(self.tree)

    def reasons_match_the_scan(self):
        """_unusable gives a reason for exactly the processes the scan calls unread."""
        unread = {pid for pid, _name in paths.process_paths().unread}
        for pid in map(int, filter(str.isdigit, os.listdir(self.proc.root))):
            why = _unusable(os.path.join(self.proc.root, str(pid)), MNT)
            self.assertEqual(bool(why), pid in unread, 'pid %d: %s' % (pid, why))


class Blockers(Base):
    def test_nothing_using_the_tree_is_free(self):
        self.proc.add(10, cwd='/home/u', fds=['/dev/null', 'socket:[1]', 'pipe:[2]'])
        self.proc.add(11, cwd=self.real + '-other')       # a sibling sharing the prefix
        self.assertEqual(holders.blockers(self.tree), [])

    def test_a_current_folder_inside_is_held(self):
        self.proc.add(10, cwd=self.sub)
        self.assertEqual(holders.blockers(self.tree), [(self.sub, holders.HELD)])

    def test_the_root_itself_is_held(self):
        self.proc.add(10, cwd=self.real)
        self.assertEqual(holders.blockers(self.tree), [(self.real, holders.HELD)])

    def test_an_open_file_a_program_a_mapping_and_a_root_inside_are_held(self):
        inner = os.path.join(self.sub, 'f.txt')
        for pid, kwargs in ((10, {'fds': ['/dev/null', inner]}), (11, {'exe': inner}),
                            (12, {'maps': ['/usr/lib/libc.so.6', inner, '[heap]']}),
                            (13, {'root': self.sub})):
            with self.subTest(kwargs=kwargs):
                self.proc.reset()
                self.proc.add(pid, **kwargs)
                got = holders.blockers(self.tree)
                self.assertEqual(got, [(self.sub if 'root' in kwargs else inner, holders.HELD)])

    def test_a_removed_file_s_path_is_still_matched(self):
        self.proc.add(10, cwd=self.sub + paths.DELETED)
        self.assertEqual(holders.blockers(self.tree), [(self.sub, holders.HELD)])

    def test_each_path_is_named_once(self):
        self.proc.add(10, cwd=self.sub)
        self.proc.add(11, cwd=self.sub, fds=[self.sub])
        self.assertEqual(holders.blockers(self.tree), [(self.sub, holders.HELD)])

    def test_another_user_s_process_is_not_seen(self):
        self.proc.add(10, cwd=self.sub, uid=OTHER)
        self.assertEqual(holders.blockers(self.tree), [])

    def test_every_unreadable_case_of_this_user_refuses(self):
        denied = PermissionError(errno.EACCES, 'Permission denied')
        cases = {
            'cwd denied': lambda: self.proc.add(10, cwd=denied),
            'root denied': lambda: self.proc.add(10, root=denied),
            'exe denied': lambda: self.proc.add(10, exe=denied),
            'an fd denied': lambda: self.proc.add(10, fds=[denied]),
            'cwd missing while alive': lambda: self.proc.add(10, cwd=None),
            'fd list unreadable': lambda: self._replace(self.proc.add(10), 'fd', 'file'),
            'maps unreadable': lambda: self._replace(self.proc.add(10), 'maps', 'folder'),
            'not dumpable, its links denied': lambda: self.proc.add(10, owner=ROOT, cwd=denied),
            'no status, its folder unreadable': lambda: self._no_status(denied),
            'no status, its folder owned by root': lambda: self._no_status(ROOT),
            'no Uid line, its folder owned by root': lambda: self.proc.add(10, status=False, owner=ROOT),
            'a zombie leader whose thread is denied': lambda: self.proc.add(
                10, cwd=None, state='Z', tasks={11: {'cwd': denied}}),
            'a zombie leader whose task list is unreadable': lambda: self._replace(
                self.proc.add(10, cwd=None, state='Z'), 'task', 'file'),
            'a live leader whose thread cwd is denied': lambda: self.proc.add(
                10, tasks={11: {'cwd': denied}}),
            'a live leader whose thread root is denied': lambda: self.proc.add(
                10, tasks={11: {'root': denied}}),
            'a live leader whose task list is unreadable': lambda: self._replace(
                self.proc.add(10), 'task', 'file'),
            'a live leader whose thread is in another mount namespace': lambda: self.proc.add(
                10, tasks={11: {'mnt': OTHER_MNT}}),
            'a live leader whose thread namespace is denied': lambda: self.proc.add(
                10, tasks={11: {'mnt': denied}}),
            'a live leader whose thread namespace is missing': lambda: self.proc.add(
                10, tasks={11: {'mnt': None}}),
            'its mount namespace denied': lambda: self.proc.add(10, mnt=denied),
            'its mount namespace missing while alive': lambda: self.proc.add(10, mnt=None),
            'another mount namespace': lambda: self.proc.add(10, cwd='/workspaces/x', mnt=OTHER_MNT),
        }
        for name, make in cases.items():
            with self.subTest(name):
                self.proc.reset()
                make()
                self.assertEqual(holders.blockers(self.tree), [(self.whole, holders.UNREAD)])
                self.reasons_match_the_scan()

    def test_an_unreadable_process_and_a_holder_are_both_named(self):
        self.proc.add(10, cwd=PermissionError(errno.EACCES, 'Permission denied'))
        self.proc.add(11, cwd=self.sub)
        self.assertEqual(holders.blockers(self.tree),
                         [(self.sub, holders.HELD), (self.whole, holders.UNREAD)])

    def test_a_process_that_ended_while_read_is_skipped(self):
        self.proc.add(10, cwd=None, state='Z')             # a zombie: its links read ENOENT
        gone = self.proc.add(11, cwd=None)                 # its folder went away
        shutil.rmtree(gone)
        self.proc.owners[os.path.join(self.proc.root, '12')] = None
        os.makedirs(os.path.join(self.proc.root, '12'))    # listed, then gone before its owner
        self.assertEqual(holders.blockers(self.tree), [])

    def test_a_zombie_leader_with_no_other_thread_has_ended(self):
        self.proc.add(10, cwd=None, state='Z', tasks={})
        self.assertEqual(holders.blockers(self.tree), [])

    def test_a_zombie_leader_s_running_thread_holds_the_tree(self):
        inner = os.path.join(self.sub, 'f.so')
        for links, held in (({'cwd': self.sub}, self.sub), ({'root': self.sub}, self.sub),
                            ({'fds': ['/dev/null', self.sub]}, self.sub), ({'exe': inner}, inner),
                            ({'maps': ['/usr/lib/libc.so.6', inner]}, inner)):
            with self.subTest(links=links):
                self.proc.reset()
                self.proc.add(10, cwd=None, state='Z', tasks={11: links})
                self.assertEqual(holders.blockers(self.tree), [(held, holders.HELD)])

    def test_a_zombie_leader_s_namespace_is_its_threads(self):
        # an exited leader has no ns/mnt link of its own
        self.proc.add(10, cwd=None, state='Z', mnt=None)                # no thread: ended
        self.proc.add(11, cwd=None, state='Z', mnt=None, tasks={12: {'cwd': self.sub}})
        self.assertEqual(holders.blockers(self.tree), [(self.sub, holders.HELD)])
        for links in ({'mnt': OTHER_MNT}, {'mnt': PermissionError(errno.EACCES, 'denied')}):
            with self.subTest(links=links):
                self.proc.reset()
                self.proc.add(11, cwd=None, state='Z', mnt=None, tasks={12: links})
                self.assertEqual(holders.blockers(self.tree), [(self.whole, holders.UNREAD)])

    def test_a_live_leader_s_thread_standing_in_the_tree_holds_it(self):
        # a thread that called unshare(CLONE_FS) and then chdir or chroot
        for links in ({'cwd': self.sub}, {'root': self.sub}):
            with self.subTest(links=links):
                self.proc.reset()
                self.proc.add(10, cwd='/home/u', tasks={11: links})
                self.assertEqual(holders.blockers(self.tree), [(self.sub, holders.HELD)])

    def test_a_process_in_another_mount_namespace_is_unread_not_free(self):
        # a devcontainer or rootless podman process of this user: its paths are another tree's
        self.proc.add(10, cwd='/workspaces/kit', fds=['/workspaces/kit/x'], mnt=OTHER_MNT)
        self.assertEqual(holders.blockers(self.tree), [(self.whole, holders.UNREAD)])

    def test_this_process_s_mount_namespace_unread_is_not_searched(self):
        self.proc.links[os.path.join(self.proc.root, str(SELF), 'ns', 'mnt')] = PermissionError(
            errno.EACCES, 'Permission denied')
        self.assertEqual(holders.blockers(self.tree), [(self.whole, holders.NOT_SEARCHED)])

    def test_a_proc_mounted_to_hide_processes_is_not_searched(self):
        for option in ('hidepid=2', 'hidepid=invisible', 'hidepid=4', 'hidepid=ptraceable',
                       'subset=pid'):
            with self.subTest(option=option):
                self.proc.mount('rw,%s' % option)
                self.assertEqual(holders.blockers(self.tree), [(self.whole, holders.NOT_SEARCHED)])

    def test_any_proc_mount_at_proc_that_hides_processes_is_not_searched(self):
        for options in (('rw,hidepid=2', 'rw,gid=10'), ('rw,gid=10', 'rw,subset=pid', 'rw')):
            with self.subTest(options=options):
                self.proc.mount(options)
                self.assertEqual(holders.blockers(self.tree), [(self.whole, holders.NOT_SEARCHED)])
        self.proc.mount(('rw,hidepid=1', 'rw,gid=10'))
        self.assertEqual(holders.blockers(self.tree), [])

    def test_a_tree_its_file_system_shows_at_another_path_too_is_unread_not_free(self):
        # a bind mount: a process standing in the other path holds the tree under a path that is
        # not under it, so the tree is not known to be free
        elsewhere = os.path.join(FS_TOP, 'srv-bind')
        cases = {
            'the whole file system again': [(DISK, '/', elsewhere)],
            'a folder above the tree': [(DISK, inside(os.path.dirname(self.real)), elsewhere)],
            'the tree itself': [(DISK, inside(self.real), elsewhere)],
            'a folder inside the tree': [(DISK, inside(self.sub), elsewhere)],
            'the tree on its own disk, mounted twice': [
                ('8:5', '/', os.path.dirname(self.real)), ('8:5', '/', elsewhere)],
            'another folder mounted inside the tree': [
                ('8:7', '/srv/data', os.path.join(self.real, 'data'))],
            'another disk mounted at the tree, then one inside it': [
                ('8:5', '/', self.real), ('8:7', '/', self.sub)],
            'a later mount above the one holding the tree, hiding it': [
                ('8:5', '/', os.path.dirname(self.real)), ('8:9', '/', FS_TOP)],
        }
        for name, more in cases.items():
            with self.subTest(name):
                self.proc.mount(PROC_OPTIONS, more=more)
                self.assertEqual(holders.blockers(self.tree), [(self.whole, holders.UNREAD)])

    def test_another_folder_or_disk_mounted_elsewhere_leaves_the_tree_free(self):
        elsewhere = os.path.join(FS_TOP, 'srv-bind')
        cases = {
            'another folder of its file system': [(DISK, inside(self.real) + '-other', elsewhere)],
            'another disk': [('8:2', '/', elsewhere)],
            'the tree on its own disk, mounted once': [('8:5', '/', self.real)],
            'the disk it was on, once it has its own': [
                ('8:5', '/', os.path.dirname(self.real)), (DISK, '/', elsewhere)],
        }
        for name, more in cases.items():
            with self.subTest(name):
                self.proc.mount(PROC_OPTIONS, more=more)
                self.assertEqual(holders.blockers(self.tree), [])

    def test_a_scan_inside_a_pid_namespace_is_not_searched(self):
        # the kit in a container (docker, podman, a devcontainer, a WSL2 distro): the /proc it
        # mounts lists only the processes inside, and its status NSpid line names one id, yet a
        # process outside may use a worktree bound into it; only the namespace inode tells
        self.assertEqual(holders.blockers(self.tree), [])            # the first PID namespace
        link = os.path.join(self.proc.root, str(SELF), 'ns', 'pid')
        cases = {
            'a container\'s': INNER_PID,
            'unreadable': PermissionError(errno.EACCES, 'Permission denied'),
            'missing': None,
        }
        for name, value in cases.items():
            with self.subTest(name):
                self.proc.reset()
                with open(os.path.join(self.proc.root, str(SELF), 'status'), 'a',
                          newline='\n') as f:
                    f.write('NSpid:\t%d\n' % SELF)
                if value is None:
                    del self.proc.links[link]
                else:
                    self.proc.links[link] = value
                self.assertEqual(holders.blockers(self.tree), [(self.whole, holders.NOT_SEARCHED)])

    def test_a_tree_no_mount_covers_is_unread(self):
        # this process's mount table does not reach the tree (a chroot): where else it shows is
        # not known
        self.proc.mount(PROC_OPTIONS, top=os.path.join(FS_TOP, 'nowhere'))
        self.assertEqual(holders.blockers(self.tree), [(self.whole, holders.UNREAD)])

    def test_a_proc_that_hides_only_others_contents_is_searched(self):
        for option in ('hidepid=0', 'hidepid=1', 'hidepid=off', 'hidepid=noaccess', 'gid=10'):
            with self.subTest(option=option):
                self.proc.mount('rw,%s' % option)
                self.assertEqual(holders.blockers(self.tree), [])

    def test_mount_options_not_known_is_not_searched(self):
        cases = {
            'no proc mount at PROC': lambda: self.proc.mount(PROC_OPTIONS, point='/elsewhere'),
            'another file system at PROC': lambda: self.proc.mount(PROC_OPTIONS, fstype='tmpfs'),
            'no mountinfo': lambda: os.remove(os.path.join(self.proc.root, str(SELF), 'mountinfo')),
        }
        for name, make in cases.items():
            with self.subTest(name):
                self.proc.reset()
                make()
                self.assertEqual(holders.blockers(self.tree), [(self.whole, holders.NOT_SEARCHED)])

    def test_a_process_of_this_user_the_kernel_marks_not_dumpable_is_unread_not_free(self):
        # as a real kernel shows ssh-agent: its links are denied and status names this user; its
        # /proc folder is this user's on Linux 7.0 (only the entries inside are root's), so a root
        # owner here also shows the owner decides nothing
        denied = PermissionError(errno.EACCES, 'Permission denied')
        self.proc.add(10, cwd=denied, root=denied, exe=denied, mnt=denied, owner=ROOT,
                      comm='ssh-agent')
        self.assertEqual(holders.blockers(self.tree), [(self.whole, holders.UNREAD)])

    def test_this_user_as_either_the_real_user_or_the_folder_owner_is_this_user_s(self):
        self.proc.add(10, cwd=self.sub, uid=OTHER, owner=ME)    # run as this user by another
        self.assertEqual(holders.blockers(self.tree), [(self.sub, holders.HELD)])

    def test_this_user_as_any_of_the_four_status_users_is_this_user_s(self):
        # real, effective, saved, file system: a setuid program run by another user, or one that
        # dropped to this user, in a folder the kernel gives root
        for uids in ((OTHER, ME, OTHER, OTHER), (OTHER, OTHER, ME, OTHER),
                     (OTHER, OTHER, OTHER, ME)):
            with self.subTest(uids=uids):
                self.proc.reset()
                self.proc.add(10, cwd=self.sub, uid=uids, owner=ROOT)
                self.assertEqual(holders.blockers(self.tree), [(self.sub, holders.HELD)])

    def test_status_naming_another_user_is_another_user_s_even_in_a_root_folder(self):
        self.proc.add(10, cwd=self.sub, uid=OTHER, owner=ROOT)
        self.proc.add(11, cwd=self.sub, uid=ROOT)
        self.assertEqual(holders.blockers(self.tree), [])

    def test_no_proc_is_not_searched(self):
        shutil.rmtree(self.proc.root)
        self.assertEqual(holders.blockers(self.tree), [(self.whole, holders.NOT_SEARCHED)])

    def test_an_empty_proc_is_not_searched(self):
        self.proc.clear()
        self.assertEqual(holders.blockers(self.tree), [(self.whole, holders.NOT_SEARCHED)])

    def test_a_proc_that_does_not_list_this_process_is_not_searched(self):
        self.proc.clear()
        self.proc.add(10, cwd='/home/u')                   # some other process list
        self.assertEqual(holders.blockers(self.tree), [(self.whole, holders.NOT_SEARCHED)])

    def _no_status(self, owner):
        """Process 10 whose status cannot be read and whose folder `owner` owns (or raises)."""
        folder = self.proc.add(10)
        self._replace(folder, 'status', 'folder')
        self.proc.owners[folder] = owner

    def _replace(self, folder, name, kind):
        """Make `folder`/`name` a `kind` ('file' or 'folder') where the other belongs."""
        path = os.path.join(folder, name)
        if os.path.isdir(path):
            shutil.rmtree(path)
        else:
            os.remove(path)
        if kind == 'file':
            open(path, 'w').close()
        else:
            os.makedirs(path)


DENIED = PermissionError(errno.EACCES, 'Permission denied')
FORKNOEXEC = 0x40               # stat flags: forked and not exec'd since (PF_FORKNOEXEC)


def manager(uid):
    """The cgroup file of user `uid`'s systemd manager and its (sd-pam): the manager's own scope."""
    return '0::/user.slice/user-%d.slice/user@%d.service/init.scope\n' % (uid, uid)


SESSION = '0::/user.slice/user-%d.slice/session-3.scope\n' % ME     # an ssh login's processes


class LoginProcesses(Base):
    """This login's own processes the kernel will not show this user (as on stock Ubuntu 26.04:
    systemd --user holds CAP_WAKE_ALARM; (sd-pam) and sshd-session dropped from root without an
    exec, so are not dumpable) are counted in total only; every other one stays UNREAD."""

    def refused(self, pid, **kw):
        """Process `pid` of this user whose links and namespace the kernel refuses."""
        return self.proc.add(pid, cwd=DENIED, root=DENIED, exe=DENIED, mnt=DENIED, **kw)

    def sshd(self):
        """A root sshd-session (30) and its child that dropped to this user (31)."""
        self.proc.add(30, uid=ROOT, comm='sshd-session', cwd=DENIED, mnt=DENIED, cgroup=SESSION)
        self.refused(31, comm='sshd-session', ppid=30, flags=FORKNOEXEC, cgroup=SESSION)

    def test_the_user_manager_and_its_pam_keeper_are_not_holders(self):
        self.refused(20, comm='systemd', cgroup=manager(ME))
        self.refused(21, comm='(sd-pam)', ppid=20, flags=FORKNOEXEC, cgroup=manager(ME))
        self.assertEqual(holders.blockers(self.tree), [])
        self.assertEqual(holders.cwd_holders(self.tree), ([], 0, 3))

    def test_a_root_daemon_s_child_that_dropped_to_this_user_is_not_a_holder(self):
        self.sshd()
        self.assertEqual(holders.blockers(self.tree), [])

    def test_a_login_process_hides_no_holder_beside_it(self):
        self.refused(20, comm='systemd', cgroup=manager(ME))
        self.sshd()
        self.proc.add(32, comm='bash', cwd=self.sub, ppid=31, cgroup=SESSION)
        self.assertEqual(holders.blockers(self.tree), [(self.sub, holders.HELD)])

    def test_every_other_refused_process_of_this_user_stays_unread(self):
        cases = {
            "another user's manager scope": lambda: self.refused(10, cgroup=manager(OTHER)),
            'a unit under the manager': lambda: self.refused(
                10, cgroup='0::/user.slice/user-%d.slice/user@%d.service/app.slice/a.service\n'
                % (ME, ME)),
            'the manager scope as a cgroup v1 line': lambda: self.refused(
                10, cgroup='1:name=systemd:/user.slice/user-%d.slice/user@%d.service/init.scope\n'
                % (ME, ME)),
            'no cgroup, not forked': lambda: self.refused(10),
            'exec\'d under a root parent': lambda: (self.proc.add(30, uid=ROOT),
                                                   self.refused(10, ppid=30, cgroup=SESSION)),
            'forked under a parent of this user': lambda: (self.proc.add(30),
                                                           self.refused(10, ppid=30, flags=FORKNOEXEC)),
            'forked under PID 1 (an orphan)': lambda: (self.proc.add(1, uid=ROOT),
                                                       self.refused(10, ppid=1, flags=FORKNOEXEC)),
            'forked under a parent that is gone': lambda: self.refused(10, ppid=99, flags=FORKNOEXEC),
            'in the manager scope, but another namespace it shows': lambda: self.proc.add(
                10, cwd='/workspaces/x', mnt=OTHER_MNT, cgroup=manager(ME)),
            'in the manager scope, its namespace missing while alive': lambda: self.proc.add(
                10, cwd=DENIED, mnt=None, cgroup=manager(ME)),
        }
        for name, make in cases.items():
            with self.subTest(name):
                self.proc.reset()
                make()
                self.assertEqual(holders.blockers(self.tree), [(self.whole, holders.UNREAD)])
                self.reasons_match_the_scan()


class MountOptions(unittest.TestCase):
    def test_every_proc_mount_at_the_point_is_read_and_unescaped(self):
        text = ('21 1 8:1 / / rw - ext4 /dev/sda1 rw\n'
                '22 21 0:21 / /my\\040proc rw,nosuid shared:12 - proc proc rw,hidepid=2\n'
                '23 21 0:22 / /my\\040proc rw master:3 - proc proc rw,gid=10\n')
        self.assertEqual(paths.proc_options(text, '/my proc'),
                         {'rw', 'nosuid', 'hidepid=2', 'gid=10'})
        self.assertIsNone(paths.proc_options(text, '/proc'))


class CwdHolders(Base):
    def test_holders_are_named_with_the_unreadable_and_total_counts(self):
        self.proc.add(10, cwd=self.sub, comm='godot')
        self.proc.add(11, cwd='/home/u', fds=[self.sub])     # an fd is no cwd holder
        self.proc.add(12, cwd=PermissionError(errno.EACCES, 'Permission denied'))
        self.proc.add(13, cwd=self.sub, uid=OTHER)
        self.assertEqual(holders.cwd_holders(self.tree), ([(10, 'godot', self.sub)], 1, 5))

    def test_no_proc_names_nobody(self):
        shutil.rmtree(self.proc.root)
        self.assertEqual(holders.cwd_holders(self.tree), ([], 0, 0))


class Describe(Base):
    def test_each_code_has_its_words(self):
        self.proc.add(10, cwd=self.sub, comm='godot')
        text = '\n'.join(holders.describe(self.tree, [(self.sub, holders.HELD),
                                                      (self.whole, holders.UNREAD)], cwd='/'))
        self.assertIn('blocked  %s  in use by a process of this user' % self.sub, text)
        self.assertIn('blocked  %s  not known to be free: a process of this user could not be read'
                      % self.whole, text)
        self.assertIn('holder   pid 10  godot  cwd %s' % self.sub, text)
        text = '\n'.join(holders.describe(self.tree, [(self.whole, holders.NOT_SEARCHED)], cwd='/'))
        self.assertIn('not searched: the process list (%s) cannot be read' % paths.PROC, text)

    def test_each_unread_process_is_named(self):
        self.proc.add(10, cwd=DENIED, mnt=DENIED, comm='ssh-agent')
        self.proc.add(11, mnt=OTHER_MNT, comm='podman')
        self.proc.add(12, cwd=DENIED, mnt=DENIED, comm='systemd', cgroup=manager(ME))
        why = holders.blockers(self.tree)
        self.assertEqual(why, [(self.whole, holders.UNREAD)])
        text = '\n'.join(holders.describe(self.tree, why, cwd='/'))
        self.assertIn('unread   pid 10  ssh-agent  a process of this user this scan could not read'
                      ' in full, so it may hold the tree', text)
        self.assertIn('unread   pid 11  podman  ', text)
        self.assertNotIn('pid 12', text)
        self.assertIn('scanned  4 process(es), 2 of this user unreadable', text)


class WhyNotFree(Base):
    def setUp(self):
        super().setUp()
        ticks = mock.patch.object(os, 'sysconf', lambda name: {'SC_CLK_TCK': 100}[name], create=True)
        ticks.start()
        self.addCleanup(ticks.stop)
        self.uptime = os.path.join(self.proc.root, 'uptime')
        with open(self.uptime, 'w') as f:
            f.write('1000.50 900.00\n')

    def added(self):
        """The lines why_not_free puts after holders.describe's."""
        why = holders.blockers(self.tree)
        self.assertEqual(why, [(self.whole, holders.UNREAD)])
        lines, first = why_not_free(self.tree, why).splitlines(), holders.describe(self.tree, why)
        self.assertEqual(lines[:len(first)], first)
        return lines[len(first):]

    def test_each_unread_process_gives_its_reason(self):
        self.proc.add(5, uid=ROOT, comm='daemon')
        self.proc.add(10, cwd=DENIED, mnt=DENIED, comm='agent', ppid=5,
                      cgroup='0::/system.slice/a\n', start=2000)
        self.proc.add(11, cwd=DENIED, uid=(ME, ROOT, ROOT, ROOT), comm='a (b) tool',
                      ppid=99, flags=paths.PF_FORKNOEXEC, start=99050)
        self.proc.add(12, mnt=OTHER_MNT, comm='podman', ppid=10)
        self.proc.stat(SELF, ppid=12)
        bare = self.proc.add(13, comm='bare', owner=ROOT)
        open(os.path.join(bare, 'status'), 'w').close()
        os.remove(os.path.join(bare, 'stat'))
        self.assertEqual(self.added(), [
            '  reason   pid 10 agent  ns/mnt EACCES; uids 1000/1000/1000/1000; '
            'cgroup /system.slice/a; exec since fork yes; parent 5 uids 0/0/0/0; '
            'age 980 s; ancestor yes',
            '  reason   pid 11 a (b) tool  cwd EACCES; uids 1000/0/0/0; '
            'cgroup ?; exec since fork no; parent 99 uids ENOENT; age 10 s; ancestor no',
            '  reason   pid 12 podman  ns/mnt another mount namespace; uids 1000/1000/1000/1000; '
            'cgroup ?; exec since fork yes; parent 10 uids 1000/1000/1000/1000; age 1000 s; '
            'ancestor yes',
            '  reason   pid 13 bare  its users cannot be read; uids ?; cgroup ?; exec since fork ?; '
            'parent ?; age ENOENT; ancestor no'])
        os.remove(self.uptime)
        os.remove(os.path.join(self.proc.root, str(SELF), 'stat'))
        for line in self.added():
            self.assertTrue(line.endswith('; age ENOENT; ancestor ENOENT'), line)

    def test_a_process_the_scan_does_not_call_unread_gets_no_reason(self):
        self.proc.add(5, uid=ROOT, cwd=DENIED, mnt=DENIED)              # another user's
        self.proc.add(10, tasks={11: {}})                               # read in full
        self.proc.add(20, cwd=DENIED, mnt=DENIED, cgroup=manager(ME))   # this login's own
        self.proc.add(21, cwd=DENIED, mnt=DENIED, ppid=5, flags=FORKNOEXEC)
        self.proc.add(30, cwd=None, mnt=None, state='Z')                # ended
        self.proc.add(31, cwd=None, mnt=None, state='Z', tasks={32: {}})    # its thread read in full
        self.proc.add(40, cwd=DENIED)                                   # unread, beside them
        self.assertEqual(paths.process_paths().unread, [(40, 'python3')])
        self.reasons_match_the_scan()

    def test_each_way_a_mount_aliases_the_tree_is_named(self):
        bind, holds = os.path.join(FS_TOP, 'srv-bind'), '%s / on %s (ext4) ' % (DISK, FS_TOP)
        above = os.path.dirname(self.real)
        for name, more, top, want in (
                ('its device again', [(DISK, '/', bind)], FS_TOP,
                 [holds + 'holds the tree', '%s / on %s (ext4) aliases it' % (DISK, bind)]),
                ('another device over the holding one', [('8:8', '/', above), ('8:9', '/', FS_TOP)],
                 FS_TOP, ['8:8 / on %s (ext4) holds the tree' % above,
                          '8:9 / on %s (ext4) aliases it' % FS_TOP]),
                ('another device in the tree', [('8:9', '/', self.sub)], FS_TOP,
                 [holds + 'holds the tree', '8:9 / on %s (ext4) aliases it' % self.sub]),
                ('none holds it', [], bind, ['no mount holds the tree'])):
            with self.subTest(name):
                self.proc.mount(PROC_OPTIONS, more=more, top=top)
                self.assertEqual(self.added(), ['  mounts   ' + line for line in want])

    def test_many_unread_processes_and_mounts_stay_in_the_line_budget(self):
        for pid in range(10, 22):
            self.proc.add(pid, mnt=DENIED, comm='agent%d' % pid)
        self.proc.mount(PROC_OPTIONS, more=[
            (DISK, '/', os.path.join(FS_TOP, 'srv-%d' % n)) for n in range(6)])
        added = self.added()
        self.assertEqual(len(added), 15)
        self.assertEqual(added[5], '  mounts   and 2 more')
        self.assertEqual(sum(line.startswith('  reason   pid ') for line in added), UNREAD_SHOWN)
        self.assertEqual(added[-1], '  reason   and 4 more')


class ProcessCwds(Base):
    def test_the_scan_reads_proc_on_linux(self):
        self.proc.add(10, cwd=self.sub, comm='bash')
        self.proc.add(11, cwd=PermissionError(errno.EACCES, 'Permission denied'))
        self.proc.add(12, cwd='/', uid=OTHER)
        (cwds, unreadable, total), why = classify.process_cwds()
        self.assertIsNone(why)
        self.assertEqual(sorted(cwds), [(10, 'bash', self.sub), (SELF, 'kit-test', TOP)])
        self.assertEqual((unreadable, total), (1, 4))

    def test_no_proc_is_no_answer(self):
        shutil.rmtree(self.proc.root)
        got, why = classify.process_cwds()
        self.assertIsNone(got)
        self.assertIn('the process list cannot be read', why)

    def test_an_empty_list_is_no_answer(self):
        self.proc.clear()
        got, why = classify.process_cwds()
        self.assertIsNone(got)
        self.assertIn('lists no process', why)


@posix_only('real processes read through the real /proc')
class Live(unittest.TestCase):
    def setUp(self):
        self.tree = tempfile.mkdtemp(prefix='kit-held-live-')
        self.addCleanup(shutil.rmtree, self.tree, True)

    def child(self, code, cwd=None):
        p = subprocess.Popen([sys.executable, '-c', code], cwd=cwd, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.wait, 30)
        self.addCleanup(p.kill)
        self.assertEqual(p.stdout.readline().strip(), 'ready')
        return p

    def test_a_process_standing_in_the_tree_holds_it(self):
        p = self.child('print("ready", flush=True); input()', cwd=self.tree)
        real = os.path.realpath(self.tree)
        self.assertIn((real, holders.HELD), holders.blockers(self.tree))
        found, _unread, _total = holders.cwd_holders(self.tree)
        self.assertIn(p.pid, [pid for pid, _n, _w in found])
        cwds, why = classify.process_cwds()
        self.assertIsNone(why)
        self.assertIn((p.pid, real), [(pid, where) for pid, _n, where in cwds[0]])

    def test_an_open_file_in_the_tree_holds_it(self):
        path = os.path.join(self.tree, 'f.txt')
        with open(path, 'w') as f:
            f.write('x')
        self.child('f = open(%r); print("ready", flush=True); input()' % path)
        self.assertIn((os.path.realpath(path), holders.HELD), holders.blockers(self.tree))

    def test_a_tree_nothing_uses_is_free(self):
        # on stock systemd this login's manager, its (sd-pam) and sshd-session are refused to
        # this user; they are not holders (paths._login_process)
        why = holders.blockers(self.tree)
        if why:
            self.fail('not free:\n' + why_not_free(self.tree, why))

    def test_a_not_dumpable_process_standing_in_the_tree_is_unread(self):
        # as an agent host that marks itself not dumpable shows: none of its links can be read
        p = self.child(NOT_DUMPABLE + 'print("ready", flush=True); input()', cwd=self.tree)
        why = holders.blockers(self.tree)
        self.assertIn((os.path.abspath(self.tree), holders.UNREAD), why)
        self.assertIn('unread   pid %d  python' % p.pid, '\n'.join(holders.describe(self.tree, why)))

    def test_an_orphaned_fork_of_a_not_dumpable_process_is_unread(self):
        # forked and never exec'd, its parent gone: PID 1 (or a subreaper) adopts it, which is
        # not a root daemon's dropped child
        p = self.child(NOT_DUMPABLE + ORPHAN, cwd=self.tree)
        orphan = int(p.stdout.readline())
        self.addCleanup(_kill, orphan)
        p.wait(30)
        self.assertNotEqual(paths._ppid(os.path.join(paths.PROC, str(orphan))), p.pid)
        self.assertIn((os.path.abspath(self.tree), holders.UNREAD), holders.blockers(self.tree))


# a child's first lines: mark itself not dumpable (prctl PR_SET_DUMPABLE 0), as Linux allows
NOT_DUMPABLE = 'import ctypes; ctypes.CDLL(None).prctl(4, 0, 0, 0, 0)\n'
# then fork a child that never execs and waits on stdin, print its pid, and exit
ORPHAN = ('import os, sys\n'
          'pid = os.fork()\n'
          'if pid == 0:\n'
          '    sys.stdin.readline()\n'
          '    os._exit(0)\n'
          'print("ready", flush=True)\n'
          'print(pid, flush=True)\n'
          'os._exit(0)\n')


def _kill(pid):
    import signal
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


if __name__ == '__main__':
    unittest.main()
