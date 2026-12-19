"""Which packs a kit tree carries only by their interface (docs/plugin-source.md "Packs from their own
repository"): the pack's own files live in its own repository and the plugin export lays them over the
kit, so a kit checkout holds content/packs/<pack>/interface.json and none of the pack's skills. The tests
that check a pack's files in the tree (tests/content/test_packs.py, tests/skills/test_skills.py,
tests/codex/test_content.py) read it here, from kitlib.content's one statement of a pack's own paths."""
from kitlib import content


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
