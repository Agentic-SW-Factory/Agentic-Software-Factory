"""Codex's own hook policy: what only this host needs, judged before kitlib.guard (kitlib.hookrun.main
`screen`). The role policy every host shares is kitlib.guard.rolepolicy; this is what step 4 left in
the Codex branch's guard_adapter and actions.py.

It holds a session the kit marks (PM_KIT_ROLE set; kitlib.host.sessionmark). An unmarked chat is held
only by the shared rules, which count it as an agent session and never as the owner's
(kitlib.guard.rules agent_session, is_owner_session).

  screen(action, environ) -> Decision or None
    host-tool         a tool call outside ALLOWED_TOOLS (kind other), or an MCP tool other than the
                      lock's read tools, the kit read server's (kit_read_call) and, for a role
                      whose role file lists the server's capability, a KIT_SERVED write server's
                      (kit_write_call), and, for a PACK_MARKS session, a content pack's server
                      (pack_server) its repository leaves on (pack_off): an unknown tool may act in
                      ways no guard rule sees. The mark is PM_KIT_ROLE, so a process the topic
                      session starts from its shell (a `codex exec` among them) has it too. Agent
                      spawning and messaging tools are outside it until a child's role reaches its
                      hooks (README.md "Not verified").
    host-shell-patch  a shell command that runs apply_patch: a patch sent through the shell is not
                      seen as the edits it makes; the native apply_patch tool is (events.parse).
    host-shell        a call whose shape the guard cannot fully judge (events.CodexAction refusal:
                      a named cmd.exe or unreadable shell, a TTY, input fed to a command or a
                      running process). A call that names no shell is not refused here: events.parse
                      reads it in each shell it may run in, and the guard judges every reading.
    host-role-edit    an edit inside the session's own checkout by a read, test or lander role (its
                      role file's mode), unless its role file's `writes` names the file: whatever the
                      repository's guard.role_policy says, since Codex agent files carry no tool
                      list to keep an edit tool from such a role (the Codex branch's guard_adapter
                      held them so). Temp and scratch folders stay the write jail's.
Every deny is tagged with the role the guard holds the call as (rules.tag_role: `subagent` for a
marked session, kitlib.hookrun.main.unidentified).
"""
from kitlib.host import sessionmark
from kitlib.host import Decision
from kitlib.host.content import KIT_SERVERS, WRITE_SERVERS

# The kit MCP servers Codex serves (mcp.json, content.MCP_SERVERS; shell/mcp/kit_server.py): the read
# server, kit-records and kit-git (a builder's commit and sync_base, F8). kit-coord and kit-land reach
# Codex only through the controller registry (docs/mcp-port.md "Owner decisions" Q2).
KIT_SERVED = ('kit', 'kit-records', 'kit-git')

READ_TOOLS = frozenset({'Read', 'Grep', 'Glob', 'WebSearch', 'WebFetch', 'view_image', 'read_file', 'list_dir',
                        'list_mcp_resources', 'list_mcp_resource_templates', 'read_mcp_resource'})
# Local task bookkeeping and questions to the user: no process, file or peer operation.
BOOKKEEPING_TOOLS = frozenset({'update_plan', 'create_goal', 'update_goal', 'get_goal', 'clock__curr_time',
                               'request_user_input', 'request_user_input_async'})
# write_stdin: a poll is allowed; text sent to a running process carries a refusal (events.parse),
# which screen turns into a host-shell deny.
ALLOWED_TOOLS = READ_TOOLS | BOOKKEEPING_TOOLS | {'write_stdin'}
PATCH_PROGRAMS = ('apply_patch', 'apply-patch')
NO_EDIT_MODES = ('read', 'test', 'lander')
# The marks a content pack's MCP servers open to (pack_server): a topic session the owner drives
# (kitlib.launcher.start.topic), never a coordinator or a worker.
PACK_MARKS = ('topic',)
TAG = '[kit guard: rule=%s role=%s]'


def _deny(rule, what, instead, action=None):
    role = 'subagent' if getattr(action, 'agent', None) else 'main'
    return Decision('deny', rule, '%s Instead: %s %s' % (what, instead, TAG % (rule, role)), instead)


def role_edit(action, mark):
    """The host-role-edit Decision for an edit by a read, test or lander role in its own checkout,
    else None (module docstring). The mode comes from the kit's role file only
    (kitlib.content.role_mode): a repository's roles table cannot loosen it."""
    if action.kind != 'edit':
        return None
    import os
    from types import SimpleNamespace
    from kitlib import content, kitroot
    from kitlib.git import repo
    from kitlib.guard import rolepolicy
    kit = kitroot.root()
    mode = content.role_mode(mark, kit)
    if mode not in NO_EDIT_MODES:
        return None
    cwd = action.cwd or os.getcwd()
    top = repo.classify(cwd).top or cwd
    target = rolepolicy.edit_path(action, cwd)
    if not target or not rolepolicy.inside(target, top) or \
            rolepolicy.role_may_write(SimpleNamespace(kit=kit), mark, target, top):
        return None
    return _deny('host-role-edit', '%s of %s: the %s role (mode %s) does not edit files in the checkout it works '
                 'in (%s).' % (action.tool or 'An edit', action.path, mark, mode, top.replace('\\', '/')),
                 'return the change to the coordinator as text in your report', action)


def lock_read_tools():
    """The lock MCP server's read tools: every tool it serves (kitlib.lockmcp.server is read-only,
    docs/lock-mcp.md "No write tools")."""
    from kitlib.lockmcp import server
    return frozenset(server.TOOLS)


def lock_read_call(tool):
    """True for one of the lock MCP server's read tools under the server's own name
    (kitlib.lockmcp.tool_prefix for Codex: mcp__machine_lock__<tool>), never another server's
    tool of the same name."""
    from kitlib import lockmcp
    prefix = lockmcp.tool_prefix('codex')
    return isinstance(tool, str) and tool.startswith(prefix) and tool[len(prefix):] in lock_read_tools()


def kit_tool(tool):
    """(server, tool name) for one of a KIT_SERVED server's own tools (kitlib.kitmcp.tool_module(server)
    .TOOLS) under that server's own name (kitlib.lockmcp.tool_prefix for Codex: mcp__<server>__<tool>, kit-records as kit_records),
    else None: never another server's tool of the same name. A server's tool module is imported only
    for a call under its name."""
    if not isinstance(tool, str):
        return None
    from kitlib import lockmcp
    for server in KIT_SERVED:
        prefix = lockmcp.tool_prefix('codex', server=server)
        if tool.startswith(prefix):
            from kitlib import kitmcp
            name = tool[len(prefix):]
            return (server, name) if name in kitmcp.tool_module(server).TOOLS else None
    return None


def kit_read_call(tool):
    """True for one of the kit read server's tools (mcp__kit__<tool>, kit_tool). The read server is
    open to every caller (docs/mcp-port.md)."""
    found = kit_tool(tool)
    return found is not None and found[0] == 'kit'


def kit_write_call(tool, mark):
    """True for one of a kit write server's tools (kit_tool) when the role `mark` lists the server's
    capability (kitlib.host.content.KIT_SERVERS) in the kit's role file (kitlib.content.role_lists:
    an old role name reads as its new one, `capabilities: all` lists every one, an unknown role
    none). The same check kit-mcp-grant and the server's ceiling make (docs/mcp-port.md F7)."""
    found = kit_tool(tool)
    if found is None or found[0] not in WRITE_SERVERS:
        return False
    from kitlib import content, kitroot
    return content.role_lists(mark, KIT_SERVERS[found[0]], kitroot.root())


def pack_server(tool, mark):
    """(pack, server) when `mark` is in PACK_MARKS and `tool` is one of a pack server's tools
    (mcp__<server>__<name>, kitlib.lockmcp.tool_prefix for Codex) for a server a content/packs.json
    pack lists and the Codex plugin serves (content.MCP_SERVERS: blender and comfy), else None.
    Every tool of such a server, not a list: the pack's code is the pack repository's. packs.json
    is read alone (parse_packs, not load_packs's walk of the skill folders), and a missing or
    malformed one is None on purpose: uncaught, it would reach kitlib.hookrun.main's catch-all,
    which denies every tool."""
    if mark not in PACK_MARKS or not isinstance(tool, str):
        return None
    import os
    from kitlib import content as kcontent, kitroot, lockmcp
    from hosts.codex.adapter import content as codex_content       # it imports this module
    try:
        with open(os.path.join(kitroot.root(), *kcontent.PACKS_REL.split('/')), 'rb') as f:
            packs = kcontent.parse_packs(f.read())
    except (OSError, kcontent.ContentError):
        return None
    for pack in packs:
        for server in pack.mcp:
            prefix = lockmcp.tool_prefix('codex', server=server)
            if server in codex_content.MCP_SERVERS and tool.startswith(prefix) and len(tool) > len(prefix):
                return pack.name, server
    return None


def _unplaced(path):
    """kitlib.guard.place.classify's fallback in pack_off: an UNKNOWN Place where it would start git."""
    from kitlib.git import repo
    return repo.Place(repo.UNKNOWN, None, 'a layout only git can place, and the guard runs no git here',
                      None, None)


def pack_off(pack, cwd):
    """None when the repository `cwd` is in leaves `pack` on (its main checkout's .kit.json
    `packs`, as kitlib.launcher.start.packs_off reads it), else why the pack's servers are closed.
    Read with no git, inside the hook's deadline: the place from the guard's filesystem reader
    (kitlib.guard.place; a layout it would hand to git is unplaced), the main checkout as
    kitlib.guard.context main_top derives it, and the packs section alone (no derived repo field)."""
    import os
    from kitlib import config as kconfig
    from kitlib.git import repo
    from kitlib.guard import place
    cwd = cwd or os.getcwd()
    p = place.classify(cwd, fallback=_unplaced)
    if p.kind == repo.MAIN:
        main = p.top
    elif p.kind == repo.LINKED and p.common and os.path.basename(p.common).lower() == '.git':
        main = os.path.dirname(p.common)
    else:
        return 'the guard cannot tell which repository %s is in (%s)' % (cwd.replace('\\', '/'), p.detail)
    try:
        on = kconfig.load(main, sections=('packs',)).section('packs').get(pack)
    except (OSError, kconfig.ConfigError) as e:
        return 'cannot read %s: %s' % (kconfig.config_path(main).replace('\\', '/'), e)
    return None if on is not False else '%s turns the %s pack off (.kit.json packs)' % (main.replace('\\', '/'), pack)


def patch_in_shell(action):
    """The apply_patch program a shell Action runs, or None."""
    from kitlib.guard import commands, commands_nested, rules
    from kitlib.guard import shell as sh
    text = action.command
    if not isinstance(text, str) or not text.strip():
        return None
    parsed = commands_nested.read(text, rules.SHELLS.get(action.shell, sh.BASH), action.workdir or action.cwd)
    for cmd in parsed.commands:
        inv = commands.invocation(cmd)
        if inv is not None and inv.name.lower() in PATCH_PROGRAMS:
            return inv.name
    return None


def screen(action, environ):
    mark = sessionmark.mark(environ)
    if mark is None:
        return None                             # an unmarked chat: the shared rules alone
    refusal = getattr(action, 'refusal', '')
    if refusal:
        return _deny('host-shell', 'A Codex agent session runs only calls the kit guard can judge, and %s.' % refusal,
                     'run it as one plain command in PowerShell or Git Bash, or return it to your caller', action)
    d = role_edit(action, mark)
    if d is not None:
        return d
    if action.kind == 'other' and action.tool not in ALLOWED_TOOLS:
        return _deny('host-tool', '%s is not a tool the kit has reviewed for a Codex agent session: no guard '
                     'rule can see what it does.' % (action.tool or 'This tool'),
                     'return the operation to your caller, who can do it or have the kit review the tool', action)
    if action.kind == 'mcp':
        found = pack_server(action.tool, mark)
        off = pack_off(found[0], action.cwd) if found else None
        if not (lock_read_call(action.tool) or kit_read_call(action.tool) or kit_write_call(action.tool, mark)
                or (found and off is None)):
            return _deny('host-tool', '%s is not an MCP tool a Codex agent session may call: the kit reviews only '
                         'the machine lock\'s and the kit server\'s read tools here, kit-records\' and kit-git\'s '
                         'tools for a role whose role file lists mcp-kit-records or mcp-kit-git, and a content '
                         'pack\'s servers for a topic session%s.'
                         % (action.tool, ' (closed here: %s)' % off if off else ''),
                         'use those read tools, or return the operation to your caller', action)
    if action.kind == 'shell':
        found = patch_in_shell(action)
        if found:
            return _deny('host-shell-patch', '`%s` run through the shell edits files the guard never sees as '
                         'edits.' % found, 'use the apply_patch tool itself', action)
    return None
