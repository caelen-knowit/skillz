# Concepts

| Concept | What it is | Triggered by | Runs |
|---|---|---|---|
| **Skill** | Folder with `SKILL.md` (+ optional reference files): instructions for a kind of task | Claude when the description matches, or you as `/name` | In the main conversation |
| **Agent** | Markdown file: system prompt, tool allowlist, optional model. A specialist worker | Claude delegating, or you asking | In its own context; only the final report comes back |
| **Command** | Markdown file: a saved prompt run as `/name` with arguments | You | In the main conversation |
| **Hook** | Shell command the harness runs on an event (before/after a tool call, on stop) | The harness, always | Outside the model; Claude cannot skip it |
| **Plugin** | Bundle of skills, agents, commands, hooks and MCP servers, installed together | You, once | n/a |
| **Instruction file** | `CLAUDE.md` / `AGENTS.md` and memory: standing rules loaded every session | Loaded automatically | In context |
| **MCP server** | Connector that gives Claude external tools (Linear, Slack, ...) | Claude | Outside, over MCP |

Skill vs command: a skill can also be run as `/name`, so use a command only for a simple prompt
you always start by hand. Skill vs agent: use a skill to make Claude follow a method in the
current conversation, an agent for bulky or read-only work where you only want the conclusion.
Hook vs instruction: use a hook for what must always happen, an instruction for what Claude
should usually do.
