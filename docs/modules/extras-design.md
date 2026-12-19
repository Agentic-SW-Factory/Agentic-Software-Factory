# Extras design

Low-level design of the `optional/` packages. The high-level design is ARCHITECTURE.md ("Layers": apps, Optional) and wins on a conflict.

## Contract

- **`optional/` is installed on demand.** The core never imports it (`tests/host/test_layering.py`), and the kit works with none of it. An optional package may import `kitlib`; it follows the same rule as an entry point.
- **The Blender and ComfyUI MCP servers and `optional/comfy/` are the creative pack's**, in its own repository at the same paths (`kitlib/blendermcp`, `kitlib/comfymcp`); the plugin export lays them over the kit. Every import, script and name they share with the core is listed in `content/packs/creative/interface.json`, and the core imports none of them (docs/content.md "The pack's interface").
- **The agent bridge** (`optional/bridge/`) is agent-to-agent messaging: a core, a service, an MCP front end, and one half per host under `optional/bridge/hosts/<name>/`. A host name appears there and in its peer list, nowhere else in the bridge.
- **`optional/loadnode/`** is the forced command a load node runs. **`optional/procwatch/`**, **`optional/agenttemp/`** and **`optional/usage/`** are small scheduled helpers.
- Anything heavy an extra starts goes through the machine lock like any other run.

## Packages and files

| Path | Holds |
|---|---|
| `optional/bridge/` | Core, service, MCP front end, host halves, `peers.json` |
| `optional/loadnode/`, `procwatch/`, `agenttemp/`, `usage/` | One helper each |

## State

The bridge keeps its own message store. Nothing here writes the kit's data.

## Errors

An extra that is not installed is reported as not installed; no core tool fails for its absence.

## Adding to it

A new optional package: a folder under `optional/` that imports `kitlib` and is imported by nothing in it. If the core must know of it, the core gets a seam (a config key, a registry entry), never an import.

## Tests

Each optional package's own tests.

## Reference

optional/bridge/README.md, docs/load-nodes.md, docs/machine-setup.md ("Extras").
