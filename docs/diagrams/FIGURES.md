# SynapseOS diagrams — figure captions

Vector `.svg` plus print-ready `.png` (2×, ~3900–4200 px wide). Use the SVG in
LaTeX or Word where you can; the PNG is there for slide decks that will not
take vector art.

| File | Suggested caption |
|------|-------------------|
| `system-architecture.png` | **Figure 4.1** System architecture of SynapseOS. Interaction clients sit on `synapse-core`; the model never reads `/proc` and never gets a shell. |
| `assistant-architecture.png` | **Figure 4.2** Assistant runtime. Request → UNIX socket JSON-RPC → `Core.handle` → Planner (xAI) → `ToolBroker` gated by `Policy`, with every step appended to the audit log. |
| `use-case.png` | **Figure 4.3** Use case diagram. `«include»` is behaviour that always runs; `«extend»` is the optional consent prompt on kill, throttle, close and `shell_run`. |
| `class-diagram.png` | **Figure 4.4** Class diagram of `usr/lib/synapseos/synapseos`. `Core` composes Planner, Policy, ToolBroker, Sampler and Config. |
| `sequence.png` | **Figure 4.5** Sequence diagram of a destructive request in `assist` mode: the planner proposes `proc_kill`, Policy demands consent, and only local code touches the session. |

## Planned vs implemented

Anything drawn with a **dashed amber outline and a PLANNED pill** is not in the
current build. Do not describe it as working software. As of this revision that
is:

- **Scheduler** — time and event routines ("at 17:30, close the work apps").
  There is no scheduling subsystem in `synapse-core` and no systemd timer for
  it; the planner is request-response, capped at `MAX_STEPS = 8`.
- **polkit helper** — named system verbs for Wi-Fi, packages and power.
  `sys_status` currently reads that state but cannot change it.

## Two claims to keep straight in the report

1. **The assistant is not an administrator.** `tools.py` refuses `sudo`, `su`,
   `pkexec`, `doas`, `passwd`, `chpasswd`, `visudo`, `newgrp` and `sg`. Session
   verbs run as the user. This is the security story worth telling, not a gap
   to paper over.
2. **`AppGroup.windows` is `list[str]`.** It holds window titles, not `Window`
   objects, so there is deliberately no association between `AppGroup` and
   `Window` in Figure 4.4. `AppGroup.pids` is what groups `Process`.

## Regenerate

```bash
python3 generate.py          # SVG + HTML only
python3 generate.py --png    # ...and rasterise at 2× with headless chromium
```

Canvas heights are derived from content, so adding a step to a figure grows the
page instead of colliding with the footer. Labels that sit over a connector are
haloed in the page colour and, where several converge, spread apart by
`deconflict()` — prefer adjusting the layout over hand-tuning offsets.

Sources of truth: `archiso/airootfs/usr/lib/synapseos/synapseos/` and
`docs/GOAL.md`.
