"""Which packs a kit tree carries only by their interface (docs/plugin-source.md "Packs from their own
repository"): the pack's own files live in its own repository and the plugin export lays them over the
kit, so a kit checkout holds content/packs/<pack>/interface.json and none of the pack's skills. The tests
that check a pack's files in the tree (tests/content/test_packs.py, tests/skills/test_skills.py,
tests/codex/test_content.py, tests/content/test_render.py) read it here, from kitlib.content's one
statement of a pack's own paths."""
import functools
import os

from kitlib import content
from kitlib.machinepaths import tree_files


def external(paths, read):
    """{pack: its own paths (kitlib.content.pack_own_paths)} for each content/packs.json pack whose
    interface file is among `paths` (kit-relative, posix) and whose skills folder is not. `read` maps
    a path of `paths` to its bytes; {} with no packs file."""
    have = set(paths)
    if content.PACKS_REL not in have:
        return {}
    hosts = content.host_names(read(content.HOSTS_REL) if content.HOSTS_REL in have else None)
    out = {}
    for pack in content.parse_packs(read(content.PACKS_REL)):
        rel = content.interface_rel(pack.name)
        skills = content.PACK_SKILLS_REL % pack.name + '/'
        if rel in have and not any(p.startswith(skills) for p in have):
            out[pack.name] = content.pack_own_paths(content.parse_interface(read(rel), hosts, rel), pack.name)
    return out


@functools.lru_cache(maxsize=None)
def _own(root):
    """Every external pack's own paths in the kit checkout `root`, read once per root."""
    def read(path):
        with open(os.path.join(root, *path.split('/')), 'rb') as f:
            return f.read()

    return tuple(own for paths in external(tree_files(root), read).values() for own in paths)


def present(root, rel):
    """True when kit-relative `rel` (posix) is a file or folder under the kit checkout `root`, or is on
    an external pack's own paths: the export, which lays the pack over the kit, holds it."""
    return (os.path.exists(os.path.join(root, *rel.split('/')))
            or any(rel == own.rstrip('/') or (own.endswith('/') and rel.startswith(own)) for own in _own(root)))
