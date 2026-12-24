"""The guard's `design-first` rule (docs/guard-rules.md): a source write in a linked worktree whose branch has no
approved design, where the repository's review level asks for one (kitlib.config.policy.review_level, by the main
checkout's config), judged from the backlog records alone (kitlib.backlog.opener: a design pull, a record's design
approval). kitlib.guard.rules_edit runs it in edit_target. The guard writes nothing for it and reads no transcript."""
import os

from kitlib import config as kconfig
from kitlib.git import repo

from . import jail
from .rules_base import fwd, refuse

DESIGN_FIRST_INSTEAD = ('with no record, pull one: `backlog.py pull <ID> --design`. Write the design into the '
                        'record\'s `## Design` (`backlog.py set <ID> --body-file`; skill builder, step 3) and '
                        'report it to your coordinator; it has a fresh analyst review it and publishes that review '
                        'onto the record (tool `design_review_publish` with `record`, or `verdict.py design -C '
                        '<worktree> --record <ID> --review <agent id>`). A design that changed needs a fresh review.')
DESIGN_PULL_INSTEAD = ('a design pull claims no scope, so its branch writes no source that needs a design yet '
                       '(at `"repo".review` `architecture`: a new source file; at `all`: any). '
                       'Once the design is approved, claim the scope on this branch: `backlog.py pull %s` '
                       '(it moves `design:` to `design_base:`; docs/backlog.md "Design pulls"), then write again.')
STORE_UNREAD_INSTEAD = ('no source write that needs a design (at `"repo".review` `architecture`: a new source file; at '
                        '`all`: any) passes in this worktree until the backlog store reads. A merge that left '
                        'the `.kit.json`, or the file its "backlog" section names, conflicted: `git merge --abort` '
                        'and tell your coordinator (skill branch-sync, step 6); anything else: send your '
                        'coordinator this message.')


def level(ctx, target):
    """The review level `target`'s checkout is held to, read in its main checkout, never in the worktree: `all` when
    its config cannot be read or no main checkout is found. A `.kit.json` missing from the main checkout's files is
    read at its HEAD, so deleting it lowers nothing."""
    cfg = ctx.config(target)
    try:
        if cfg is not None and not cfg.found:
            cfg = kconfig.load_at(ctx.main_top(target), 'HEAD')
    except kconfig.ConfigError:
        cfg = None
    return 'all' if cfg is None else kconfig.policy.review_level(cfg)


def creates_source(forms, rels):
    """True when the write makes a new source file: one of `forms` (its path as named and as opened) is not there and
    one ends in a source suffix, unless it is an art script (`rels`: them repo-relative, None outside)."""
    return (any(p.lower().endswith(kconfig.policy.SOURCE_SUFFIXES) for p in forms)
            and not all(map(os.path.lexists, forms))
            and not all(r and kconfig.policy.art_script(r) for r in rels))


def design_first(event, ctx, target, role, what, code=False):
    """A source write in a linked worktree whose branch has no approved design (docs/guard-rules.md `design-first`):
    passed at `none`, and at `architecture` unless it creates a source file (creates_source). Else refused for a
    detached HEAD, a store that cannot be read (opener.branch_designs, uncached; STORE_UNREAD_INSTEAD), and a design
    pull not yet claimed (DESIGN_PULL_INSTEAD). Else opener.record_approval decides (no self-review). Docs, tests and
    content paths pass (policy.design_exempt, as named and as opened). Known limits: docs/guard-rules.md."""
    place = ctx.place(target)
    if code or place.kind != repo.LINKED:
        return None
    from .rules_edit import file_key
    forms = jail.real(target), file_key(target)
    rels = [fwd(p[len(top):]).strip('/').lower() if jail.inside(p, top) else None   # outside its top: source
            for p, top in zip(forms, (jail.real(place.top), file_key(place.top)))]
    from . import gaterole
    if kconfig.policy.design_exempt(rels, lambda: ctx.config(target)) or gaterole.may_allow(event, ctx):
        return None
    held = level(ctx, target)
    if held == 'none' or held == 'architecture' and not creates_source(forms, rels):
        return None
    branch, why = ctx._head_branch(target)[0], 'its HEAD is detached'
    if branch:
        from kitlib.backlog import opener
        rows, why = opener.branch_designs(place.top, branch)
        if held := [r[0] for r in rows or () if r[1]]:
            return refuse('design-first', role, '%s: the branch %s of the worktree %s holds %s as a design pull '
                          '(`design:`).' % (what, branch, fwd(place.top), ', '.join(held)),
                          DESIGN_PULL_INSTEAD % held[0])
        if rows is None:
            return refuse('design-first', role, '%s: the guard cannot tell whether the branch %s of the worktree %s '
                          'has an approved design review: the backlog store cannot be read (%s).'
                          % (what, branch, fwd(place.top), why), STORE_UNREAD_INSTEAD)
        if (why := opener.record_approval(rows, getattr(event, 'agent', None))[2]) is None:
            return None
    return refuse('design-first', role, '%s: the branch %s of the worktree %s has no approved design review: %s.'
                  % (what, branch or '(none)', fwd(place.top), why), DESIGN_FIRST_INSTEAD)
