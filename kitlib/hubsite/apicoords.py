"""kitlib.hubsite.apicoords: the api's coordinator routes ("Coordinators" below): which repo
coordinators run, and the owner's start of one on an account. kitlib.hubsite.api re-exports every
name here.

Coordinators. GET coordinators (ANY) answers {repos, accounts, running, queued, last_start}:
`repos` one {repo, key, problem} per repo with an agent entry (kitlib.launcher.state
repo_coordinators: key null and `problem` set when its coordinator cannot be told); `accounts`
[{n, signed_in}] of launcher.accounts (Api's launcher_accounts, default machine_accounts; null and
`accounts_error` when they cannot be read); `running` [{repo, key, session, account, since, by}]
from the process list joined with sessions.json (kitlib.launcher.lookup running_coordinators:
since is the earliest creation time of the stem's live processes, epoch seconds), `running_error`
when the listing fails or times out; `queued` the repos whose start is waiting for the hub's
restart job, and `last_start` {repo: {account, at, code, lines}} of each repo's last owner start
(Api.coord_starts, set by serve.build from the job; none without it). `lines` are launch.py's
own output, which can name a path on this machine: only the local owner (Request.full) sees them
whole; any other caller's have each absolute path cut to `.../<its last part>`, as apifindings
cuts a finding's. When the agent entries cannot be read, `coordinators_error` and no rows.

POST coordinators/start (OWNER: the role alone decides, as for the owner's other writes, so the
owner on this machine or through the tunnel, where only the Access-verified owner is OWNER;
kitlib.hubsite.tunnel "Who may pass") takes {repo, account}: repo a
repo GET coordinators lists with a key; account `auto` or one of launcher.accounts, compared as
text (Settings.account_numbers()). The key is the repo's coordinator's, never taken from the caller.
It queues `launch.py start --session KEY --account N` on the hub's restart job (Api.coord_start,
set by serve.build: kitlib.hubjobs.coord_restart "Owner starts"), which runs it at once, and answers
{queued: repo, key, account}, which names no path. Refused: an agent `forbidden` (the route's role);
a repo not listed, or one with
a `problem`, `invalid` field repo; an account not listed `invalid` field account; no restart job on
this hub `unavailable`.

POST coordinators/plain (PLAIN_ROLE: the owner on this machine, and through the tunnel only the
owner logged in through Access, as a lock write) takes {account}, one of launcher.accounts (never
`auto`: a plain session needs an account that trusts its folder). It queues `launch.py plain
--account N` on the same job (Api.plain_start: kitlib.hubjobs.coord_restart "Owner starts") and
answers {queued: true, account}. Refused: an account not listed `invalid` field account; no job
`unavailable`. GET coordinators gives its state as `plain_queued` and `plain_last` (the job's
asked_view, passed through; lines cut as last_start's), and each `accounts` row its
`plain_trusted`: the account is signed in and trusts the plain folder (machine_accounts).
"""
import subprocess

from kitlib.launcher import accounts as A
from kitlib.launcher import lookup as llookup
from kitlib.launcher import settings as lsettings
from kitlib.launcher import state as lstate
from kitlib.proc import listing

from kitlib.launcher.settings import LaunchError

from .apibase import LOCK_WRITE, _fields, _invalid
from .apifindings import _unpathed
from .store import HubError

PROC_TIMEOUT_S = 15             # the process listing, as the hub's restart job lists it
AUTO = 'auto'
# who may start a plain session: the owner here, and the strong owner through the tunnel (owner question
# on the tunnel role; OWNER would open it to any owner the tunnel lets in)
PLAIN_ROLE = LOCK_WRITE


def machine_processes():
    """The process rows of this machine (Api's default processes)."""
    return listing.list_processes(timeout=PROC_TIMEOUT_S)


def machine_accounts(home=None):
    """[{n, signed_in, plain_trusted}] of launcher.accounts in number order (Api's default
    launcher_accounts). plain_trusted: signed in, and its launch folder trusts start.plain_folder()
    (False on every row when AGENT_TEMP is unset). One .claude.json read per account: the page asks
    only when its Settings section is shown or after a save or start there."""
    from kitlib.launcher import start as lstart     # here: loading it reads the kit's role roster
    s = lsettings.load(home)
    try:
        folder = lstart.plain_folder()
    except LaunchError:
        folder = None
    rows = []
    for n in s.account_numbers():
        signed = bool(A.account_signed_in(s, n))
        rows.append({'n': str(n), 'signed_in': signed,
                     'plain_trusted': signed and folder is not None and _trusts(s, n, folder)})
    return rows


def _trusts(s, n, folder):
    launch = A.launch_dir(s, n)
    return A.folder_trusted(None if s.is_default(launch) else launch, folder, s.home)


def _repos(api):
    """(repo_coordinators rows, agent entries, error text or None)."""
    try:
        entries = list(api.coordinator_entries())
    except Exception as e:      # noqa: BLE001 - shown, never a failed read of the page
        return [], [], "sessions.json's agent entries cannot be read (%s)" % type(e).__name__
    return lstate.repo_coordinators(entries), entries, None


def _starts(api):
    fn = api.coord_starts
    try:
        got = fn() if fn is not None else None
    except Exception:           # noqa: BLE001 - the page answers whatever the job does
        got = None
    return got if isinstance(got, dict) else {}


def coordinators_list(api, req):
    repos, entries, error = _repos(api)
    out = {'repos': [{'repo': r, 'key': k, 'problem': p} for r, k, _, _, p in repos]}
    if error:
        out['coordinators_error'] = error
    try:
        out['accounts'] = list(api.launcher_accounts())
    except Exception as e:      # noqa: BLE001 - shown, never a failed read of the page
        out['accounts'], out['accounts_error'] = None, 'launcher.accounts cannot be read (%s)' % type(e).__name__
    try:
        out['running'] = llookup.running_coordinators(entries, api.processes())
    except subprocess.TimeoutExpired:
        out['running'], out['running_error'] = [], 'the process listing timed out'
    except Exception as e:      # noqa: BLE001 - shown, never a failed read of the page
        out['running'], out['running_error'] = [], 'the processes cannot be listed (%s)' % type(e).__name__
    repo_of = {k: r for r, k, _, _, _ in repos if k is not None}
    got = _starts(api)
    out['queued'] = sorted(repo_of[k] for k in (got.get('queued') or ()) if k in repo_of)
    out['last_start'] = {repo_of[k]: _outcome(v, req) for k, v in (got.get('last') or {}).items()
                         if k in repo_of}
    out['plain_queued'] = bool(got.get('plain_queued'))
    out['plain_last'] = _outcome(got.get('plain_last'), req)
    return out


def _outcome(v, req):
    """An owner start's outcome as this caller sees it: whole for the local owner, else its
    lines with no absolute path (apifindings._unpathed)."""
    if req.full or not isinstance(v, dict) or not isinstance(v.get('lines'), list):
        return v
    return dict(v, lines=[_unpathed(x) if isinstance(x, str) else x for x in v['lines']])


def coordinators_start(api, req):
    b = _fields(req, ('repo', 'account'), required=('repo', 'account'))
    repo, account = b.get('repo'), b.get('account')
    if not isinstance(repo, str):
        raise _invalid('repo is a string', 'repo')
    if isinstance(account, bool) or not isinstance(account, (str, int)):
        raise _invalid('account is a number or "auto"', 'account')
    account = str(account)
    repos, _, error = _repos(api)
    if error:
        raise _invalid(error, 'repo')
    keys = {r: (k, p) for r, k, _, _, p in repos}
    if repo not in keys:
        raise _invalid('repo %r has no coordinator entry in sessions.json (GET coordinators lists them)'
                       % repo, 'repo')
    key, problem = keys[repo]
    if key is None:
        raise _invalid('repo %r: %s' % (repo, problem), 'repo')
    if account != AUTO:
        _check_account(api, account, 'account is "auto" or one of %s, not %r')
    if api.coord_start is None:
        raise HubError('unavailable', "this hub has no coordinator restart job (no launcher state_dir), "
                       'so it starts no coordinator', 'repo')
    api.coord_start(key, account)
    return {'queued': repo, 'key': key, 'account': account}


def _check_account(api, account, refusal):
    """Refuse (`invalid`, field account) an account that is not one of launcher.accounts."""
    try:
        known = [str(a.get('n')) for a in api.launcher_accounts()]
    except Exception as e:  # noqa: BLE001 - nothing to check against: refused
        raise _invalid('launcher.accounts cannot be read (%s)' % type(e).__name__, 'account')
    if account not in known:
        raise _invalid(refusal % (', '.join(known) or 'none', account), 'account')


def coordinators_plain(api, req):
    account = _fields(req, ('account',), required=('account',)).get('account')
    if isinstance(account, bool) or not isinstance(account, (str, int)):
        raise _invalid('account is an account number', 'account')
    account = str(account)
    _check_account(api, account, 'account is one of %s, not %r')
    if api.plain_start is None:
        raise HubError('unavailable', "this hub has no coordinator restart job (no launcher state_dir), "
                       'so it starts no plain session', 'account')
    api.plain_start(account)
    return {'queued': True, 'account': account}
