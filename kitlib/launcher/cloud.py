"""A cloud (claude.ai/code) session started from a linked worktree (docs/launcher.md "Cloud").

  start   `claude --cloud <lead + brief> -n <name>`: the session clones the GitHub remote at the
          worktree's branch, works on that branch and pushes it

The brief goes to the cloud word for word, so a brief naming a local path or an email address is
refused. The CLI runs with the host readers' CLOUD_ENV (feature-flag fetching off), which turns off
--cloud's upload of the local repository: a start works only by cloning from GitHub, so HEAD must be on origin.
The CLI refuses --cloud without an interactive terminal, so it runs in a terminal of its own
(Host.cloud), and its exit code alone says whether the session was made; its output is not read.
A refusal is a LaunchError: nothing started.
"""
import os
import re

from kitlib.git import refs
from kitlib.git import repo as gitrepo
from kitlib.host import registry, sessionmark
from kitlib.launcher import accounts as A
from kitlib.launcher import start as kstart
from kitlib.launcher.settings import LaunchError

# what a brief may not hold: it leaves this machine as written. Looked for outside http(s) URLs
# (URL): a drive path (<drive>:\ or <drive>:/), an MSYS drive path (/z/), a share (\\server\ or //server/),
# ~/, /home/, /Users/, and the home and app-data variables of cmd, PowerShell and sh
URL = re.compile(r'https?://\S+', re.I)
LOCAL_PATH = re.compile(r'(?<![A-Za-z0-9])[A-Za-z]:[\\/]'
                        r'|(?<![\w.:/-])/[A-Za-z]/'
                        r'|\\\\[^\\\s]+\\|(?<![\w:])//[\w.-]+/'
                        r'|~[\\/]|/home/|/Users/'
                        r'|%(?:USERPROFILE|APPDATA|LOCALAPPDATA|HOMEPATH|HOMEDRIVE)%'
                        r'|\$env:(?:USERPROFILE|APPDATA|LOCALAPPDATA|HOMEPATH|HOME)\b'
                        r'|\$\{HOME\}|\$HOME\b', re.I)
EMAIL = re.compile(r'([A-Za-z0-9._%+-]+)@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}')
LEAD = ('You are a cloud worker for this repository. Create the branch %(branch)s at commit %(sha)s '
        '(git checkout -b %(branch)s %(sha)s) and do all your work on it. Commit by explicit paths, each '
        'message ending with the trailer `Co-Authored-By: %(name)s <your model> <%(email)s>`, naming your own '
        'model. Push only that branch (git push origin %(branch)s); never force-push, never push another '
        'branch, never merge or land. Your task follows.\n\n')


def brief_problem(text):
    """Why `text` may not go to the cloud (a local path or an email address), else None. A
    noreply@ address and a git@<host>: remote URL are allowed."""
    m = LOCAL_PATH.search(URL.sub(' ', text))
    if m:
        return 'a local path (%s)' % m.group(0)
    for m in EMAIL.finditer(text):
        local = m.group(1).lower()
        if local == 'noreply' or (local == 'git' and text[m.end():m.end() + 1] == ':'):
            continue
        return 'an email address (%s)' % m.group(0)
    return None


def upload_switch():
    """(the variables that stop the CLI uploading the local repository, the lowest CLI version that
    honours them): the default host's readers' CLOUD_ENV and CLOUD_MIN_VERSION (accounts._host_reads).
    A host with either missing: a LaunchError."""
    reads = A._host_reads()
    env, least = getattr(reads, 'CLOUD_ENV', None), getattr(reads, 'CLOUD_MIN_VERSION', None)
    if not env or not least:
        raise LaunchError('The host names no way to turn off the local upload of a cloud start. Nothing was started.')
    return dict(env), least


def version_of(text):
    """The first dotted version in `text` as a tuple of ints, or None."""
    m = re.search(r'\b(\d+)\.(\d+)\.(\d+)\b', text or '')
    return tuple(int(x) for x in m.groups()) if m else None


def check_version(host, folder, environ, least):
    """Refuse (LaunchError) a CLI older than `least` (a tuple) or whose version cannot be read: an
    older one ignores the no-upload variable."""
    rc, said = host.cli_version(folder, environ)
    got = version_of(said) if rc == 0 else None
    if got is None or got < tuple(least):
        raise LaunchError('The session CLI is %s; a cloud start needs %s or later, which honours the no-upload '
                          'variable. Nothing was started.'
                          % ('version %s' % '.'.join(map(str, got)) if got else 'of a version that could not be read '
                             '(%s)' % (said or '').strip()[:200], '.'.join(map(str, least))))


def start(settings, host, worktree, brief, account='auto', name=None, force=False, plan=False):
    """Start a cloud session for the linked worktree `worktree` (its branch, its HEAD) with the
    text of `brief` (a file; relative to the worktree). The lines to print, or a LaunchError with
    nothing started. `plan`: say what would run; no fetch, no start."""
    out = []
    if not os.path.isdir(worktree or ''):
        raise LaunchError('No folder at %s' % worktree)
    worktree = os.path.abspath(worktree)
    place = host.place(worktree)
    if place.kind != gitrepo.LINKED:
        raise LaunchError('%s is not a linked worktree (%s): a cloud session works on its own branch, never '
                          "from a main checkout; make one with the repo's worktree tool first. Nothing was started."
                          % (worktree, 'a main checkout' if place.kind == gitrepo.MAIN else place.detail))
    branch, why = refs.current_branch(worktree)
    sha, why2 = refs.head(worktree)
    if not branch or not sha:
        raise LaunchError('%s: no branch or HEAD commit (%s). Nothing was started.'
                          % (worktree, why or why2 or 'a detached HEAD'))
    brief_path = os.path.abspath(brief if os.path.isabs(brief) else os.path.join(worktree, brief))
    if not os.path.isfile(brief_path):
        raise LaunchError('No brief file at %s' % brief_path)
    with open(brief_path, encoding='utf-8') as f:
        text = f.read()
    problem = brief_problem(text)
    if problem:
        raise LaunchError('The brief %s holds %s, and a cloud brief goes off this machine as written: make it '
                          'self-contained and machine-free. Nothing was started.' % (brief_path, problem))
    acct = kstart._pick_or(settings, host, account, out)
    folder = A.launch_dir(settings, acct)
    A.check_headroom(settings, acct, host.now(), force, out)
    kstart.check_trusted(settings, folder, worktree, 'account %s' % acct)
    repo = os.path.basename(os.path.dirname(place.common)) if place.common else os.path.basename(worktree)
    name = name or '%s-cloud-%s' % (repo, branch.rsplit('/', 1)[-1])
    who = registry.host(kstart.CLI_HOST).profile.attribution
    prompt = LEAD % dict(branch=branch, sha=sha, name=who.name, email=who.email) + text
    args = ['--cloud', prompt, '-n', name]
    no_upload, least = upload_switch()
    if plan:
        return out + ['Would run in %s, account %s (%s): --cloud <the lead and the brief, %d characters> '
                      '-n %s' % (worktree, acct, folder, len(prompt), name),
                      'Environment: %s; every host variable and the session marks dropped (no fetch of origin '
                      'and no CLI version read was made; it needs %s or later)'
                      % (' '.join('%s=%s' % kv for kv in sorted(no_upload.items())), '.'.join(map(str, least))),
                      'The prompt:', prompt]
    on = host.on_origin(worktree)
    if on is not True:
        raise LaunchError('%s (HEAD %s) is %s: a cloud session clones from GitHub, so push the branch first. '
                          'Nothing was started.' % (branch, sha, 'not on origin' if on is False
                                                    else 'not known to be on origin (git fetch or branch failed)'))
    environ = sessionmark.child_environment(os.environ, None, additions=no_upload)
    check_version(host, folder, environ, least)
    rc, said = host.cloud(args, folder, worktree, environ)
    if rc is None and said in (A.TIMED_OUT % A.TIMEOUT, A.NO_RESULT):
        return out + ['%s. The cloud session %s may have started: look for it in ListAgents or the cloud '
                      'sessions list before any retry.' % (said, name)]
    if rc is None:
        raise LaunchError('The --cloud start did not run: %s. Nothing was started.' % said)
    if rc != 0:
        raise LaunchError('The --cloud start exited %d. Nothing was started. Its message showed in the terminal '
                          'it ran in: on Windows a window of its own, now closed, so it is not kept.' % rc)
    return out + ['Started the cloud session %s on %s at %s (account %s). Its id and link showed in the terminal '
                  'it ran in (on Windows a window of its own, now closed): find it by name in ListAgents or the '
                  'cloud sessions list.' % (name, branch, sha, acct)]
