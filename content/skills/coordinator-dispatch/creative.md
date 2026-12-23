# Creative dispatches

Read from skill `coordinator-dispatch`, "The brief".

- Art that is code (skill `specialty-tech-art`), scripted 3D props (skill `specialty-3d-assets`)
  and scripted character rigs (skill `specialty-rigging`) go to senior-worker at least, unless the repo's Art rules set the build tier; sound
  (skill `specialty-sound`; the agent cannot hear, so its report ends in a question you put to the
  owner) to worker at least, senior-worker for design; video delivery (skill
  `specialty-video-delivery`: a finished video made ready for the owner to post) to worker at least; never weak-worker. All but video delivery work against an art
  direction the owner has decided or, where none exists, by the concepts step; the route is the
  pack's (specialty-tech-art/creative.md in the pm-kit-creative repo). A need no route meets -> the
  owner, not another agent.
- Launched sessions start without Blender, ComfyUI or Suno, and their agents too: before a 3D or Blender
  (ComfyUI generation, or Suno sound) dispatch, a coordinator launched without `--mcp blender` (`--mcp comfy`, or `--mcp suno`) posts
  one owner hub to-do (skill hub-ops step 3) carrying two commands in order, `launch.py stop --name <session>` then the exact `launch.py start ... --mcp blender` (`--mcp comfy`, or `--mcp suno`) line, to relaunch it with that flag.
- Every creative brief but video delivery's carries the creative brief block: the whole section "The brief block" of
  specialty-tech-art/creative.md in the pm-kit-creative repo.
  Cannot fill FEEL: ask the repo's consultant once, using the agent's options as the question (none running: decide, and note it in status). Only an owner-only question (<kit>/docs/engineering-rulings.md) goes on the hub.
  STYLE GOAL (the style or use the work is judged against, set before round 1, the owner's own words, unchanged across rounds): take it from the repo's Art direction or style sheet, then the picked concept (new work: the owner's pick sets the style), then words the owner already stated that the consultant's notes hold (it relays, never decides); else ask the owner on the hub, an exception to the sentence above. Never decide or guess it.
- Anything new with a creative choice starts with concepts: "Concepts first" in
  specialty-tech-art/creative.md in the pm-kit-creative repo; what "the reference" is, that file's
  section "The brief block" defines. Art and UI concepts are the director's dispatches (roster file,
  "Tier rules", "Art and UI direction"); sound keeps its own concepts and tier; builds keep their tiers.
- Visual output: as the repo profile says; default a self-contained HTML (images inlined base64)
  in the agent's scratch folder, report leading with its absolute path. Never relay a bare
  worktree image path; an image nobody opened has not been reviewed; with a target reference
  image, where the art critic is available (`packs.creative`), no render set (experiments and hub
  attachments included) reaches the owner before a fresh critic's verdict on it.
- Art team flow (art that ships on screen). The art director (senior-worker + `specialty-tech-art`,
  direction mode) takes the owner-picked concept to a style sheet and asset sheet; the builders
  (senior-worker + `specialty-tech-art` for scenes, shaders and lighting, `specialty-3d-assets` for
  props, `specialty-rigging` for rigs and animation), one per area, build from them and never edit
  the sheet; the critic (skill `specialty-art-critique`; tier in the roster file) lists what looks
  wrong each round, a fresh dispatch each time. You re-dispatch the builder with its list until the
  verdict is PASS. The style and asset sheets are the director's (roster file, "Tier rules", "Art and
  UI direction"); builds, rigs and fixes keep their tiers. After a PASS the director's final look
  check runs on the passed round; its gaps reopen the loop. The record's one design review approves
  an envelope: its `## Design` holds every value (parts, files, budgets, look target, STYLE GOAL),
  and any edit to it needs a fresh review. Rounds inside it follow the critic's list with no fresh design review, noted by the
  builder in `## Rounds` (a level-2 heading after `## Design`, other sections byte-identical). A new
  file or part, a raised budget or a changed look target or STYLE GOAL leaves it: the builder reports
  that and never edits `## Design`; you catch it at the round report (skill branch-review B.2 checks
  files only). The look guards or tests a builder writes during rounds (not the skill branch-review
  B.3a `look PASS`/`look FAIL` line) report and never fail a round until the critic passes the look;
  a guard that cites the record's `## Owner answer` or a rulebook rule binds from the start.
- Stops: "Visual loop" step 4 of specialty-tech-art/creative.md in the pm-kit-creative repo: a round
  the critic cannot call visibly closer "stops the loop" and comes back to you with the blocker
  named: you name the real lever and re-dispatch, or decide it and note why. Two flat rounds in a row
  is "the hard stop": the consultant gets the best round and its open list to accept (none running:
  you decide and note it). The builder's brief carries the "Visual loop" section of that file.
- Art lessons (owner rule `art.lessons-self-file`): the session using the creative pack (never the read-only critic) writes each lesson a critique's `Lessons:` block names, and each piece of owner art guidance, as it works, into the pm-kit-creative repo's knowledge/asset-generation/lessons/ (the file chosen by its INDEX.md "Adding a lesson"), unless a file there already says it; nothing else is filed: no rule, record, to-do or pack coordinator. The edit lands as a pm-kit-creative branch, by that repo's own route.
- Creative library (knowledge/asset-generation/LIBRARY.md, pm-kit-creative). The brief names the library
  folder and category (path unknown: skip this block, say so). The builder reads that category's session
  records (dated notes; the rules for making art are the pack's lessons tree, which wins), searches entries
  before generating, then adds what it keeps, with entries, and one session record. No data root: read only; follows LIBRARY.md's "Lessons" fall-back.
- A category improves by the Art team flow above, run per area, with the flat-round stop and the
  consultant's best-round gate unchanged; the category's final round goes to the owner to judge
  ("until satisfied"), and its slice record notes "satisfied" and the date. One slice record per
  category, filed when it starts; order: concept and critique, image, sound, 3D, rigging, tech
  art, video (the owner may change it).
