"""The --plain-trust mode (docs/machine-setup.md "Plain-session trust"): the owner's one-off write of
one account's trust of the plain folder (kitlib.launcher.start.plain_folder), so a plain session the
hub starts there shows no trust prompt.

The file is the one the launcher reads (kitlib.launcher.accounts.trust_file, on the account's launch
folder); the one key written is projects[<folder>].hasTrustDialogAccepted, through the host's
with_trust, every other key and the file's layout kept (settings.read and settings.write). A file
that re-serialised unchanged does not give back its own bytes is refused: writing one key would
rewrite the whole file. A dry run by default; --apply backs the file up, re-reads it, writes the key
on what it then holds and reads it back. Nothing runs this but the owner: no launch, hub start or
hub job calls it.
"""
import datetime
import os

from kitlib.config import user as kuser
from kitlib.config.types import ConfigError
from kitlib.launcher import accounts
from kitlib.launcher import settings as lsettings
from kitlib.launcher.settings import LaunchError

from .common import Plan, Report, free_name, kit_file
from . import settings

SECTION = 'trust'
# the trust file and the host's command are named from the path and hosts.json (settings.host_name), never here
NOT_LAID_OUT = ("account %(n)s's %(file)s is not laid out as the kit writes JSON; writing one key would "
                "rewrite the whole file. Nothing was written: trust the folder by hand (open %(host)s in "
                "%(folder)s under account %(n)s and accept the prompt)")
LOST = "account %(n)s's %(file)s lost the key: a live session rewrote it; close it and run again"
NO_FILE = ("no %(path)s: %(host)s was never opened on account %(n)s; open %(host)s once under account %(n)s, "
           "then run again")


def _words(path, n, **more):
    return dict(more, n=n, path=path, file=os.path.basename(path), host=settings.host_name())


class TrustContext(object):
    """What the --plain-trust mode reads: `account` (the number given), the kit (its guard file
    proves it is a kit checkout) and `home` (the launcher config's and the default account's)."""

    def __init__(self, account, kit, home=None):
        self.account = str(account or '')
        self.kit = os.path.abspath(kit)
        self.home = os.path.abspath(home) if home else kuser.home_dir()


def edit(path, folder, n):
    """(raw bytes, new bytes or None when the key already holds true, key): the file at `path` as it
    is now with `folder` trusted. ValueError naming why it cannot be: not there, a link, not a
    JSON object, laid out as the kit does not write it, `projects` or its entry not an object."""
    if not os.path.isfile(path):
        raise ValueError(NO_FILE % _words(path, n))
    shared = settings.shared_link(path)
    if shared:
        raise ValueError('%s is %s; replacing it would split it from the file it shares' % (path, shared))
    with open(path, 'rb') as f:
        raw = f.read()
    try:
        layout, data = settings.read(raw)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise ValueError('%s cannot be read as a JSON object' % path)
    if settings.write(layout, data) != raw:
        raise ValueError(NOT_LAID_OUT % _words(path, n, folder=folder))
    new = accounts.with_trust(data, folder)
    if new is None:
        return raw, None, None
    old = data.get('projects') or {}
    key, = [k for k, v in new['projects'].items() if old.get(k) != v]
    return raw, settings.write(layout, new), key


def apply_trust(path, folder, n, change):
    """The change survey planned, on the file as it is now: written through settings._write (a
    backup first, named now, then a replace), then read back; RuntimeError (LOST) when the key did
    not hold. `change` (the plan's Change) gets its restore line only once the backup is there, so
    a stop before it names none. A file that trusts the folder by now is left alone: a Report
    marked `unchanged`, which the run does not count as a change made."""
    raw, new, _ = edit(path, folder, n)
    if new is None:
        said = Report(['%s already trusts %s by now: nothing written' % (path, folder)])
        said.unchanged = True
        return said
    bak = free_name('%s.machine-setup-%s-plain-trust.bak' % (path, datetime.date.today().strftime('%Y%m%d')))
    restore = 'copy "%s" over "%s"' % (bak, path)
    try:
        settings._write(path, raw, new, bak)
    finally:
        if os.path.lexists(bak):
            change.undo = restore
    if edit(path, folder, n)[1] is not None:
        raise RuntimeError(LOST % _words(path, n))
    return Report(['backup: %s' % bak, 'restore: %s' % restore])


def survey(ctx):
    """The --plain-trust plan: one key in one file, or nothing."""
    from kitlib.launcher import start                   # here: loading it reads the kit's role roster
    plan = Plan((SECTION,))
    if not os.path.isfile(kit_file(ctx.kit, settings.GUARD)):
        plan.refuse('%s is not a kit checkout (no %s)' % (ctx.kit, settings.GUARD))
        return plan
    n = ctx.account
    try:
        if not n.isdigit():
            raise LaunchError("--plain-trust '%s' must be an account number" % n)
        s = lsettings.load(ctx.home)
        launch = accounts.launch_dir(s, n)
        folder = start.plain_folder()
    except (LaunchError, ConfigError) as e:
        plan.refuse(str(e))
        return plan
    path = accounts.trust_file(launch, s.home)
    if path is None:
        plan.note(SECTION, 'this host shows no trust prompt: nothing to write')
        return plan
    try:
        _raw, new, key = edit(path, folder, n)
    except ValueError as e:
        plan.refuse(str(e))
        return plan
    if new is None:
        plan.note(SECTION, '%s already trusts %s' % (path, folder))
        return plan
    plan.add(SECTION, '%s: projects["%s"].hasTrustDialogAccepted = true, for account %s (recomputed on the file '
                      'as it is then, which is backed up first)' % (path, key, n),
             lambda: apply_trust(path, folder, n, change))
    change = plan.changes[-1]
    plan.note(SECTION, 'close every session on account %s first: a live session rewrites this file and can drop '
                       'the key; a second dry run (%s) shows whether it held' % (n, start.plain_trust_cmd(n)))
    return plan
