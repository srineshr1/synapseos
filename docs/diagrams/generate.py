#!/usr/bin/env python3
"""Generate the SynapseOS report figures (4.1 - 4.5) as SVG wrapped in HTML.

Source of truth: archiso/airootfs/usr/lib/synapseos/synapseos/ and docs/GOAL.md.
Anything drawn with the PLANNED treatment is not implemented yet.

    python3 generate.py            # write the HTML
    python3 generate.py --png      # ...and rasterise at 2x with chromium
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent

# --- palette ---------------------------------------------------------------
MAUVE = "#7C5CBF"
BLUE = "#3D6BB3"
TEAL = "#2A9B8F"
PEACH = "#C2784A"
RED = "#C64B5E"
GREEN = "#3D8B6E"
AMBER = "#B0821F"

INK = "#1E2030"
MUTED = "#5C637A"
LINE = "#3A4158"
FAINT = "#AEB4C4"
PAPER = "#F7F6F2"
WHITE = "#FFFFFF"
HEADER = "#24273A"
ELLIPSE = "#EDE6FA"
BAND = "#EFEDE6"
PLANNED_FILL = "#F3EFE4"

FONT = "Inter, 'Noto Sans', 'DejaVu Sans', sans-serif"
MONO = "'DejaVu Sans Mono', 'Noto Sans Mono', monospace"

def esc(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def svg_head(w: int, h: int, title: str) -> str:
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{esc(title)}">
  <defs>
    <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse">
      <path d="M 0 1.2 L 10 5 L 0 8.8 Z" fill="{LINE}"/>
    </marker>
    <marker id="arrow-open" viewBox="0 0 10 10" refX="9.5" refY="5" markerWidth="10" markerHeight="10" orient="auto-start-reverse">
      <path d="M 1 1 L 9 5 L 1 9" fill="none" stroke="{LINE}" stroke-width="1.5"/>
    </marker>
    <marker id="tri-empty" viewBox="0 0 12 12" refX="11" refY="6" markerWidth="10" markerHeight="10" orient="auto-start-reverse">
      <path d="M 1 1 L 11 6 L 1 11 Z" fill="{PAPER}" stroke="{LINE}" stroke-width="1.2"/>
    </marker>
    <marker id="diamond-filled" viewBox="0 0 12 12" refX="1" refY="6" markerWidth="11" markerHeight="11" orient="auto">
      <path d="M 6 1 L 11 6 L 6 11 L 1 6 Z" fill="{LINE}" stroke="{LINE}"/>
    </marker>
    <filter id="shadow" x="-10%" y="-10%" width="122%" height="126%">
      <feDropShadow dx="0" dy="1.5" stdDeviation="2.4" flood-color="#1E2030" flood-opacity="0.13"/>
    </filter>
  </defs>
  <rect width="{w}" height="{h}" fill="{PAPER}"/>
'''


def html_wrap(svg: str, w: int, h: int, title: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <title>{esc(title)}</title>
  <style>
    html, body {{ margin: 0; padding: 0; background: {PAPER};
                  width: {w}px; height: {h}px; overflow: hidden; }}
    svg {{ display: block; }}
  </style>
</head>
<body>
{svg}
</body>
</html>
"""


def text(x, y, s, *, size=13, fill=INK, weight="400", family=None,
         anchor="start", spacing=None, style="", halo=None) -> str:
    """A text run. `halo` paints the glyph outline in that colour first, so a
    label stays readable where it sits on top of a connector."""
    fam = family or FONT
    ls = f' letter-spacing="{spacing}"' if spacing else ""
    st = f' font-style="{style}"' if style else ""
    hl = (f' stroke="{halo}" stroke-width="3.6" stroke-linejoin="round"'
          f' paint-order="stroke"') if halo else ""
    return (f'<text x="{x}" y="{y}" font-family="{fam}" font-size="{size}" '
            f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}"{ls}{st}'
            f'{hl}>{esc(s)}</text>')


# When a figure opens a sink, rel() routes its labels here instead of
# emitting them inline, so they can be deconflicted and painted on top of
# every connector. None means "emit inline".
_SINK: list[dict] | None = None


def deconflict(labels, *, bw=62.0, bh=16.0, iters=90, step=0.55):
    """Spread overlapping label anchors apart along y.

    Hand-tuning offsets does not scale once several connectors converge on
    one target, so stereotype labels are registered as boxes and relaxed
    here instead. `labels` is a list of dicts with x / y keys, mutated in
    place and returned.
    """
    for _ in range(iters):
        moved = False
        for i in range(len(labels)):
            for j in range(i + 1, len(labels)):
                a, b = labels[i], labels[j]
                if abs(a["x"] - b["x"]) >= bw:
                    continue
                dy = abs(a["y"] - b["y"])
                if dy >= bh:
                    continue
                push = (bh - dy) * step + 0.4
                if a["y"] <= b["y"]:
                    a["y"] -= push
                    b["y"] += push
                else:
                    a["y"] += push
                    b["y"] -= push
                moved = True
        if not moved:
            break
    return labels


def rect(x, y, w, h, fill, *, stroke=LINE, sw=1.2, r=10, shadow=False,
         dash=None) -> str:
    filt = ' filter="url(#shadow)"' if shadow else ""
    dsh = f' stroke-dasharray="{dash}"' if dash else ""
    return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" ry="{r}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{dsh}{filt}/>')


def line(x1, y1, x2, y2, *, stroke=LINE, sw=1.2, dash=None, marker="") -> str:
    dsh = f' stroke-dasharray="{dash}"' if dash else ""
    mk = f' marker-end="url(#{marker})"' if marker else ""
    return (f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{stroke}" '
            f'stroke-width="{sw}"{dsh}{mk}/>')


def path(d, *, stroke=LINE, sw=1.2, dash=None, marker="", marker_start="",
         fill="none") -> str:
    dsh = f' stroke-dasharray="{dash}"' if dash else ""
    mk = f' marker-end="url(#{marker})"' if marker else ""
    ms = f' marker-start="url(#{marker_start})"' if marker_start else ""
    return (f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"'
            f'{dsh}{mk}{ms}/>')


def title_block(x, y, kicker, heading, sub, rule=620) -> str:
    return "".join([
        text(x, y, kicker, size=13, fill=MAUVE, weight="600", spacing="1.7"),
        text(x, y + 36, heading, size=29, fill=INK, weight="700"),
        text(x, y + 62, sub, size=14, fill=MUTED),
        line(x, y + 78, x + rule, y + 78, stroke=MAUVE, sw=2),
    ])


def caption(x, y, s) -> str:
    return text(x, y, s, size=12, fill=MUTED)


def legend(x, y, w, rows, *, title="Notation") -> str:
    """rows: list of (kind, label) or (kind, label, color).

    The sample glyph must be drawn in the same colour the diagram uses for
    that relationship, otherwise the key does not match the figure.
    """
    h = 34 + len(rows) * 24
    out = [rect(x, y, w, h, WHITE, stroke=FAINT, sw=1, r=8),
           text(x + 14, y + 22, title, size=12, fill=INK, weight="700")]
    cy = y + 44
    for row in rows:
        kind, label = row[0], row[1]
        col = row[2] if len(row) > 2 else LINE
        x1, x2 = x + 14, x + 72
        if kind == "assoc":
            out.append(line(x1, cy - 4, x2, cy - 4, stroke=col))
        elif kind == "dashed":
            out.append(line(x1, cy - 4, x2, cy - 4, dash="8 5", sw=1.25,
                            marker="arrow-open", stroke=col))
        elif kind == "solid-arrow":
            out.append(line(x1, cy - 4, x2, cy - 4, marker="arrow", stroke=col))
        elif kind == "return":
            out.append(line(x1, cy - 4, x2, cy - 4, dash="3 4", sw=1.35,
                            marker="arrow-open", stroke=col))
        elif kind == "seq-return":
            # matches msg(dashed=True): a longer dash than «extend» uses
            out.append(line(x1, cy - 4, x2, cy - 4, dash="5 4", sw=1.3,
                            marker="arrow-open", stroke=col))
        elif kind == "compose":
            # path(), not line(): only path() carries marker-start, which is
            # where the filled composition diamond lives.
            out.append(path(f"M {x1 + 12} {cy - 4} L {x2} {cy - 4}",
                            marker_start="diamond-filled"))
        elif kind == "inherit":
            out.append(line(x1, cy - 4, x2 - 2, cy - 4, marker="tri-empty"))
        elif kind == "ellipse":
            out.append(f'<ellipse cx="{x1 + 26}" cy="{cy - 4}" rx="25" ry="10" '
                       f'fill="{ELLIPSE}" stroke="{MAUVE}" stroke-width="1.3"/>')
        elif kind == "planned":
            out.append(rect(x1, cy - 13, 58, 18, PLANNED_FILL, stroke=AMBER,
                            sw=1.3, r=4, dash="5 4"))
        elif kind == "shipped":
            out.append(rect(x1, cy - 13, 58, 18, WHITE, stroke=LINE, sw=1.3, r=4))
        out.append(text(x + 86, cy, label, size=11.5, fill=MUTED))
        cy += 24
    return "".join(out)


def planned_tag(x, y) -> str:
    """Small PLANNED pill, anchored top-left at (x, y)."""
    return "".join([
        rect(x, y, 74, 17, "#F6E7C1", stroke=AMBER, sw=1, r=8.5),
        text(x + 37, y + 12.4, "PLANNED", size=9.5, fill="#7A5B12",
             weight="700", anchor="middle", spacing="0.8"),
    ])


# ===========================================================================
# Figure 4.1 - System architecture
# ===========================================================================

def system_architecture() -> tuple[str, int, int]:
    w, h = 1960, 1240
    s = [svg_head(w, h, "SynapseOS system architecture")]
    s.append(title_block(
        64, 58, "SYNAPSEOS  ·  FIGURE 4.1", "System architecture",
        "Arch Linux desktop with the assistant as a first-class session service. "
        "The ISO is the vehicle; the assistant is the product."))

    # outer system frame
    s.append(rect(64, 178, w - 128, 942, WHITE, stroke=LINE, sw=1.6, r=14))
    s.append(text(84, 208, "SynapseOS  —  live session and installed system",
                  size=16, weight="700"))
    s.append(text(84, 230,
                  "identity in /etc/os-release  ·  Caelestia Wayland session  ·  "
                  "assistant enabled with the graphical session",
                  size=12, fill=MUTED))

    def band(y, bh, label, sub=""):
        out = [rect(84, y, w - 168, bh, BAND, stroke=FAINT, sw=1, r=10),
               text(104, y + 26, label, size=12, fill=MUTED, weight="700",
                    spacing="1.5")]
        if sub:
            out.append(text(104, y + 44, sub, size=11, fill=MUTED))
        return "".join(out)

    def card(x, y, cw, ch, name, sub, detail, accent, *, planned=False):
        fill = PLANNED_FILL if planned else WHITE
        stroke = AMBER if planned else LINE
        out = [rect(x, y, cw, ch, fill, stroke=stroke, sw=1.3, r=9,
                    shadow=not planned, dash="6 4" if planned else None)]
        out.append(rect(x, y, 4.5, ch, accent, stroke="none", sw=0, r=2))
        out.append(text(x + 18, y + 27, name, size=14.5, weight="700"))
        out.append(text(x + 18, y + 47, sub, size=11.5, fill=accent,
                        weight="600"))
        yy = y + 68
        for ln in detail:
            out.append(text(x + 18, yy, ln, size=11, fill=MUTED, family=MONO))
            yy += 16
        if planned:
            out.append(planned_tag(x + cw - 92, y + 14))
        return "".join(out)

    # --- interaction clients
    s.append(band(252, 178, "INTERACTION CLIENTS"))
    s.append(card(112, 296, 540, 118, "synapseos-overlay", "Super+S overlay",
                  ["PySide6 · Qt Wayland", "text + push-to-talk + consent chips"],
                  MAUVE))
    s.append(card(700, 296, 540, 118, "synapsectl", "command line",
                  ["ask · apps · proc · audit", "pause · mode · status"], BLUE))
    s.append(card(1288, 296, 560, 118, "synapseos-mcp", "stdio MCP server",
                  ["Claude Code / Codex / OpenCode", "tools/list · tools/call"],
                  TEAL))

    # --- session service
    s.append(band(452, 258, "SESSION SERVICE  —  synapse-core.service (user unit)",
                  "one process per graphical session · UNIX socket in "
                  "$XDG_RUNTIME_DIR · no root"))
    cw, ch = 330, 132
    s.append(card(112, 512, cw, ch, "Planner", "xAI function calling",
                  ["grok-4.6 · MAX_STEPS = 8", "proposes typed tool calls"], BLUE))
    s.append(card(462, 512, cw, ch, "Policy", "observe / assist / act",
                  ["consent + remembered grants", "protected process set"], RED))
    s.append(card(812, 512, cw, ch, "ToolBroker", "19 typed OS tools",
                  ["apps · windows · browser", "proc · sys · files · shell"], PEACH))
    s.append(card(1162, 512, cw, ch, "Sampler", "perception",
                  ["/proc every 2 s · hyprctl", "SQLite first-seen store"], TEAL))
    s.append(card(1512, 512, 336, ch, "Scheduler", "time + event routines",
                  ["\"at 17:30 close work apps\"", "systemd timer per routine"],
                  AMBER, planned=True))

    # --- desktop
    s.append(band(732, 168, "DESKTOP SESSION"))
    s.append(card(112, 776, 400, 104, "Caelestia", "Hyprland + Quickshell",
                  ["Material You / Macchiato"], MAUVE))
    s.append(card(552, 776, 400, 104, "Hyprland", "windows + tiling",
                  ["focus / close / layout"], MAUVE))
    s.append(card(992, 776, 400, 104, "greetd", "tuigreet greeter",
                  ["graphical.target"], MAUVE))
    s.append(card(1432, 776, 416, 104, "PipeWire", "audio",
                  ["microphone for voice input"], MAUVE))

    # --- userspace / kernel
    s.append(band(922, 92, "USERSPACE"))
    for i, (name, sub) in enumerate([
            ("systemd", "user + system units"),
            ("pacman / paru", "official + AUR local repo"),
            ("Calamares", "live → disk installer"),
            ("polkit helper", "named system verbs"),
    ]):
        x = 112 + i * 436
        planned = name == "polkit helper"
        fill = PLANNED_FILL if planned else WHITE
        stroke = AMBER if planned else LINE
        s.append(rect(x, 950, 416, 50, fill, stroke=stroke, sw=1.2, r=8,
                      dash="6 4" if planned else None))
        s.append(text(x + 16, 972, name, size=13, weight="700"))
        s.append(text(x + 16, 990, sub, size=10.5, fill=MUTED))
        if planned:
            s.append(planned_tag(x + 330, 962))

    s.append(rect(84, 1024, w - 168, 62, "#E4E2DA", stroke=FAINT, sw=1, r=10))
    s.append(text(104, 1050, "KERNEL AND HARDWARE", size=12, fill=MUTED,
                  weight="700", spacing="1.5"))
    s.append(text(104, 1072,
                  "Linux · /proc · /sys · cgroup v2 cpu.max · signals "
                  "(SIGSTOP / SIGCONT / SIGTERM)",
                  size=11, fill=MUTED, family=MONO))

    s.append(legend(1450, 1128, 398, [
        ("shipped", "implemented and shipping in the ISO"),
        ("planned", "planned for v2 — not in the current build"),
    ], title="Build status"))
    s.append(caption(64, 1152,
                     "Interaction clients speak JSON-RPC to synapse-core over a "
                     "UNIX socket."))
    s.append(caption(64, 1174,
                     "The model never reads /proc and never gets a shell — it "
                     "calls typed tools that Policy gates."))
    s.append(caption(64, 1196,
                     "sudo · su · pkexec · doas are refused outright "
                     "(tools.py:30)."))
    s.append("</svg>\n")
    return "".join(s), w, h




# ===========================================================================
# Figure 4.2 - Assistant runtime
# ===========================================================================

def assistant_architecture() -> tuple[str, int, int]:
    # h is sized to the last caption (audit band + 108) plus a margin.
    w, h = 1960, 1046
    s = [svg_head(w, h, "SynapseOS assistant runtime architecture")]
    s.append(title_block(
        64, 58, "SYNAPSEOS  ·  FIGURE 4.2", "Assistant runtime architecture",
        "The model proposes. Policy decides. Local code acts. Every step is "
        "audited."))

    # --- top pipeline: 5 stages
    stages = [
        ("1", "Client", MAUVE, "overlay · synapsectl · MCP",
         ["Super+S overlay", "synapsectl ask \"...\"", "claude mcp add synapseos"]),
        ("2", "Transport", BLUE, "UNIX socket JSON-RPC",
         ["$XDG_RUNTIME_DIR/synapseos.sock", "newline or Content-Length",
          "peer-credential checked"]),
        ("3", "Core.handle", TEAL, "synapse-core dispatch",
         ["ask · consent · status", "tools/list · tools/call",
          "set_mode · pause · audit"]),
        ("4", "Planner", PEACH, "xAI Responses API",
         ["system prompt + snapshot", "function-calling loop",
          "MAX_STEPS = 8"]),
        ("5", "SpaceXAI", RED, "external LLM",
         ["grok-4.6", "returns function_call", "never touches the OS"]),
    ]
    bx, by, bw, bh, gap = 96, 196, 336, 188, 30
    for i, (num, name, accent, sub, lines) in enumerate(stages):
        x = bx + i * (bw + gap)
        s.append(rect(x, by, bw, bh, WHITE, stroke=LINE, sw=1.3, r=11,
                      shadow=True))
        s.append(rect(x, by, bw, 5, accent, stroke="none", sw=0, r=2.5))
        s.append(f'<circle cx="{x + 30}" cy="{by + 38}" r="15" fill="{accent}"/>')
        s.append(text(x + 30, by + 43, num, size=14, fill=WHITE, weight="700",
                      anchor="middle"))
        s.append(text(x + 56, by + 43, name, size=16, weight="700"))
        s.append(text(x + 20, by + 72, sub, size=11.5, fill=accent,
                      weight="600"))
        yy = by + 98
        for ln in lines:
            s.append(text(x + 20, yy, ln, size=11, fill=MUTED, family=MONO))
            yy += 17
        if i < len(stages) - 1:
            ax = x + bw
            s.append(line(ax + 6, by + bh / 2, ax + gap - 8, by + bh / 2,
                          marker="arrow", sw=1.4))

    # return path under the pipeline
    ret_y = by + bh + 40
    s.append(path(f"M {bx + 4 * (bw + gap) + bw / 2} {by + bh + 8} "
                  f"L {bx + 4 * (bw + gap) + bw / 2} {ret_y} "
                  f"L {bx + bw / 2} {ret_y} L {bx + bw / 2} {by + bh + 8}",
                  dash="7 5", marker="arrow", sw=1.3, stroke=MUTED))
    s.append(text(bx + 2 * (bw + gap) + bw / 2, ret_y - 9,
                  "assistant text, tool events and consent prompts are streamed "
                  "back to the client as synapse/event notifications",
                  size=11.5, fill=MUTED, anchor="middle", style="italic"))

    # --- local execution band
    ly = 500
    s.append(rect(80, ly, w - 160, 92, BAND, stroke=FAINT, sw=1, r=11))
    s.append(text(104, ly + 34, "LOCAL EXECUTION PATH", size=13, fill=INK,
                  weight="700", spacing="1.5"))
    s.append(text(104, ly + 58,
                  "the model is not on this path — it only names a tool and its "
                  "arguments; everything below runs on the machine",
                  size=11.5, fill=MUTED))
    s.append(line(bx + 3 * (bw + gap) + bw / 2, by + bh + 8,
                  bx + 3 * (bw + gap) + bw / 2, ly, dash="7 5", sw=1.4,
                  stroke=PEACH, marker="arrow"))
    s.append(text(bx + 3 * (bw + gap) + bw / 2 + 12, ly - 14,
                  "ToolBroker.call(name, arguments)", size=11.5, fill=PEACH,
                  weight="600", family=MONO))

    # --- four execution columns
    cols = [
        ("ToolBroker.call", PEACH, "19 typed tools, grouped", [
            "apps_list · apps_running · apps_launch",
            "apps_focus · apps_close · windows_list",
            "browser_open · browser_navigate · browser_tabs",
            "proc_list · proc_explain · proc_throttle",
            "proc_kill · sys_status · notify_send",
            "files_open · shell_run",
            "policy_status · policy_set_mode",
        ]),
        ("Policy.check", RED, "the gate every mutation passes", [
            "paused      → all mutating tools denied",
            "observe     → read-only tools only",
            "assist      → launch / focus / open run free",
            "assist      → kill · throttle · close · shell ask",
            "act         → shell_run still asks",
            "protected comms and PID 1 always refused",
            "remembered grants expire after the session",
        ]),
        ("Perception", TEAL, "what the assistant can see", [
            "Sampler.tick() every 2 s from /proc",
            "Process: pid, comm, cpu_pct, rss, elapsed",
            "AppGroup rolls processes up per app",
            "DesktopApp parsed from *.desktop files",
            "Window list via hyprctl or KWin dbus",
            "sysinfo: load, memory, battery, thermals",
            "SQLite keeps first-seen timestamps",
        ]),
        ("Session effects", GREEN, "how actions actually land", [
            "gtk-launch / kioclient / xdg-open",
            "hyprctl dispatch: focus and close windows",
            "cgroup v2 cpu.max for throttling",
            "SIGSTOP / SIGCONT / SIGTERM for processes",
            "notify-send for desktop notifications",
            "no sudo · su · pkexec · doas, ever",
            "every call appended to the audit log",
        ]),
    ]
    cy0, cwid, chgt = 632, 440, 232
    for i, (name, accent, sub, lines) in enumerate(cols):
        x = 96 + i * (cwid + 22)
        s.append(rect(x, cy0, cwid, chgt, WHITE, stroke=LINE, sw=1.3, r=11,
                      shadow=True))
        s.append(rect(x, cy0, cwid, 5, accent, stroke="none", sw=0, r=2.5))
        s.append(text(x + 18, cy0 + 32, name, size=15, weight="700",
                      family=MONO))
        s.append(text(x + 18, cy0 + 52, sub, size=11, fill=accent, weight="600"))
        yy = cy0 + 76
        for ln in lines:
            s.append(text(x + 18, yy, ln, size=10.5, fill=MUTED, family=MONO))
            yy += 19
        if i < 2:
            s.append(line(x + cwid + 3, cy0 + chgt / 2, x + cwid + 19,
                          cy0 + chgt / 2, marker="arrow", sw=1.3))

    # audit spine
    ay = cy0 + chgt + 34
    s.append(rect(96, ay, w - 192, 74, WHITE, stroke=GREEN, sw=1.4, r=11))
    s.append(rect(96, ay, 4.5, 74, GREEN, stroke="none", sw=0, r=2))
    s.append(text(118, ay + 28, "Audit log", size=14.5, weight="700"))
    s.append(text(118, ay + 50,
                  "append-only JSONL in $XDG_DATA_HOME/synapseos — ask · tool · "
                  "consent · mode; read it with  synapsectl audit",
                  size=11.5, fill=MUTED, family=MONO))
    for i in range(4):
        x = 96 + i * (cwid + 22) + cwid / 2
        s.append(line(x, cy0 + chgt + 3, x, ay - 3, dash="4 4", sw=1.1,
                      stroke=GREEN, marker="arrow"))

    s.append(caption(96, ay + 108,
                     "Ctrl+Alt+S pauses the assistant instantly; the overlay "
                     "shows the paused state and Policy denies every mutating "
                     "tool while it holds."))
    s.append("</svg>\n")
    return "".join(s), w, h




# ===========================================================================
# Figure 4.3 - Use case diagram
# ===========================================================================

def stick(cx, cy, name, sub="", *, side="left") -> str:
    """UML stick actor. Label sits under the figure."""
    out = [
        f'<circle cx="{cx}" cy="{cy - 34}" r="13" fill="none" stroke="{INK}" '
        f'stroke-width="1.8"/>',
        line(cx, cy - 21, cx, cy + 10, stroke=INK, sw=1.8),
        line(cx - 19, cy - 9, cx + 19, cy - 9, stroke=INK, sw=1.8),
        line(cx, cy + 10, cx - 15, cy + 34, stroke=INK, sw=1.8),
        line(cx, cy + 10, cx + 15, cy + 34, stroke=INK, sw=1.8),
        text(cx, cy + 56, name, size=14, weight="700", anchor="middle"),
    ]
    if sub:
        out.append(text(cx, cy + 74, sub, size=11, fill=MUTED, anchor="middle"))
    return "".join(out)


def uc_ellipse(cx, cy, label, *, rx=124, ry=38, accent=MAUVE, fill=ELLIPSE,
               planned=False) -> str:
    # rx must stay in step with RX in use_case_diagram(): the association
    # endpoints are solved against RX, so a mismatch puts arrowheads inside
    # the ellipse instead of on its boundary.
    stroke = AMBER if planned else accent
    dash = ' stroke-dasharray="6 4"' if planned else ""
    body = PLANNED_FILL if planned else fill
    out = [f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="{body}" '
           f'stroke="{stroke}" stroke-width="1.4"{dash}/>']
    lines = _wrap_words(label, 22)
    y0 = cy - (len(lines) - 1) * 8.5 + 4.5
    for i, ln in enumerate(lines):
        out.append(text(cx, y0 + i * 17, ln, size=12.5, anchor="middle",
                        weight="500"))
    return "".join(out)


def _wrap_words(s: str, width: int) -> list[str]:
    words, lines, cur = s.split(), [], ""
    for wd in words:
        trial = wd if not cur else f"{cur} {wd}"
        if len(trial) <= width:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = wd
    if cur:
        lines.append(cur)
    return lines


def _edge(cx, cy, rx, ry, tx, ty) -> tuple[float, float]:
    """Point on the ellipse boundary pointing toward (tx, ty)."""
    import math
    dx, dy = tx - cx, ty - cy
    ang = math.atan2(dy * rx, dx * ry)
    return cx + rx * math.cos(ang), cy + ry * math.sin(ang)


def use_case_diagram() -> tuple[str, int, int]:
    w, h = 1990, 1800
    # The corridor between the two columns has to hold two staggered
    # stereotype labels (~58px each). With C1=650, C2=1130 and RX=124 the
    # clear span is (1130-124)-(650+124) = 232px, which fits them.
    RX, RY = 124, 38
    s = [svg_head(w, h, "SynapseOS use case diagram")]
    s.append(title_block(
        64, 58, "SYNAPSEOS  ·  FIGURE 4.3", "Use case diagram",
        "Actors sit outside the system boundary. Every association is drawn "
        "directly to the use case it belongs to."))

    # system boundary
    bx, by, bw, bh = 400, 196, 1186, 1510
    s.append(rect(bx, by, bw, bh, WHITE, stroke=LINE, sw=1.6, r=6))
    s.append(text(bx + bw / 2, by + 34, "SynapseOS", size=17, weight="700",
                  anchor="middle"))
    s.append(text(bx + bw / 2, by + 56, "system boundary", size=11, fill=MUTED,
                  anchor="middle", spacing="1.2"))

    # ---- column 1: what the user directly does
    C1 = 650
    user_ucs = {
        "ask":      (300, "Ask the assistant"),
        "speak":    (400, "Speak a command"),
        "inspect":  (500, "Inspect running apps"),
        "app":      (600, "Launch, focus or close an app"),
        "file":     (700, "Open a file or URL"),
        "kill":     (800, "Kill or throttle a process"),
        "shell":    (900, "Run a shell command"),
        "mode":     (1000, "Change the policy mode"),
        "pause":    (1100, "Pause or resume the assistant"),
        "audit":    (1200, "View the audit log"),
        "key":      (1300, "Set the xAI API key"),
    }
    inst_ucs = {
        "boot":     (1530, "Boot the live session"),
        "install":  (1640, "Install SynapseOS to disk"),
    }
    routine = (1420, "Schedule a routine")

    for cy, label in user_ucs.values():
        s.append(uc_ellipse(C1, cy, label))
    for cy, label in inst_ucs.values():
        s.append(uc_ellipse(C1, cy, label, accent=BLUE, fill="#E4ECF7"))
    s.append(uc_ellipse(C1, routine[0], routine[1], planned=True))
    s.append(planned_tag(C1 + RX - 74, routine[0] - RY - 22))

    # ---- column 2: supporting behaviour, ordered to sit beside the cases
    # that include it so every relationship stays a short direct line
    C2 = 1130
    sys_ucs = {
        "plan":     (300, "Plan tool calls"),
        "trans":    (400, "Transcribe speech"),
        "read":     (520, "Read session state"),
        "effects":  (650, "Apply session effects"),
        "policy":   (850, "Enforce policy"),
        "confirm":  (1010, "Confirm a destructive action"),
        "mcp":      (1220, "Invoke OS tools over MCP"),
    }
    for key, (cy, label) in sys_ucs.items():
        accent = RED if key == "confirm" else TEAL
        fill = "#FBE9EC" if key == "confirm" else "#DFF1EF"
        s.append(uc_ellipse(C2, cy, label, accent=accent, fill=fill))

    # ---- actors
    s.append(stick(232, 800, "Desktop User", "primary"))
    s.append(stick(232, 1585, "Installer User", "Calamares live boot"))
    s.append(stick(1790, 350, "SpaceXAI", "external LLM API"))
    s.append(stick(1790, 1030, "Caelestia session", "Hyprland · /proc · xdg"))
    s.append(stick(1790, 1290, "Coding Agent", "Claude · Codex · OpenCode"))

    def assoc_to(ax, ay, cx, cy, *, rx=RX, ry=RY):
        ex, ey = _edge(cx, cy, rx, ry, ax, ay)
        return line(ax, ay, round(ex, 1), round(ey, 1), sw=1.15)

    # Desktop User -> its own use cases (clean fan, no shared bus)
    for cy, _ in user_ucs.values():
        s.append(assoc_to(268, 800, C1, cy))
    # Installer User
    for cy, _ in inst_ucs.values():
        s.append(assoc_to(268, 1585, C1, cy))
    # planned routine belongs to the Desktop User, dashed to match the
    # planned treatment
    ex, ey = _edge(C1, routine[0], RX, RY, 268, 800)
    s.append(line(268, 800, round(ex, 1), round(ey, 1), sw=1.15, dash="6 4",
                  stroke=AMBER))

    # SpaceXAI
    for k in ("plan", "trans"):
        s.append(assoc_to(1752, 350, C2, sys_ucs[k][0]))
    # Plasma session
    for k in ("effects", "read"):
        s.append(assoc_to(1752, 1030, C2, sys_ucs[k][0]))
    # Coding Agent
    s.append(assoc_to(1752, 1290, C2, sys_ucs["mcp"][0]))

    # ---- relationship connectors.
    #
    # Every stereotype label is registered here and painted after all the
    # lines, so no connector can cross over the text. Labels sit at the
    # midpoint of their own line: eight of them share the corridor between
    # the two columns, but the use cases are spaced far enough apart in y
    # that the midpoints separate on their own. deconflict() is the safety
    # net if a future edit brings two of them within a line height.
    uc_labels: list[dict] = []

    def mark(x, y, kind):
        uc_labels.append({"x": x, "y": y, "kind": kind, "anchor": "middle"})

    # «include» : base --> included (behaviour that always runs)
    def include(src_cy, dst_key):
        dcy = sys_ucs[dst_key][0]
        x1, y1 = _edge(C1, src_cy, RX, RY, C2, dcy)
        x2, y2 = _edge(C2, dcy, RX, RY, C1, src_cy)
        mark((x1 + x2) / 2, (y1 + y2) / 2, "include")
        return line(round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1),
                    dash="8 5", sw=1.25, marker="arrow-open", stroke=MAUVE)

    s.append(include(user_ucs["ask"][0], "plan"))
    s.append(include(user_ucs["speak"][0], "trans"))
    s.append(include(user_ucs["inspect"][0], "read"))
    s.append(include(user_ucs["app"][0], "policy"))
    s.append(include(user_ucs["kill"][0], "policy"))
    s.append(include(user_ucs["shell"][0], "policy"))
    s.append(include(user_ucs["app"][0], "effects"))
    s.append(include(user_ucs["file"][0], "effects"))

    # speak includes ask — both in column 1, so route it vertically
    s.append(line(C1 - 40, user_ucs["speak"][0] - RY + 4, C1 - 40,
                  user_ucs["ask"][0] + RY - 2, dash="8 5", sw=1.25,
                  marker="arrow-open", stroke=MAUVE))
    mark(C1 - 40, user_ucs["ask"][0] + RY + 20, "include")

    # MCP includes policy. Both ellipses sit in column 2, so a straight line
    # would run lengthwise through the cases between them — route it around
    # the outside instead, keeping the vertical leg relative to the column.
    vx = C2 + RX + 66
    s.append(path(f"M {C2 + RX - 6} {sys_ucs['mcp'][0]} L {vx} "
                  f"{sys_ucs['mcp'][0]} L {vx} {sys_ucs['policy'][0] + 26} "
                  f"L {C2 + RX - 4} {sys_ucs['policy'][0] + 26}",
                  dash="8 5", sw=1.25, marker="arrow-open", stroke=MAUVE))
    mark(vx + 50, sys_ucs["policy"][0] + 62, "include")

    # «extend» : extension --> base (optional behaviour, opposite direction)
    def extend(dst_cy):
        scy = sys_ucs["confirm"][0]
        x1, y1 = _edge(C2, scy, RX, RY, C1, dst_cy)
        x2, y2 = _edge(C1, dst_cy, RX, RY, C2, scy)
        mark((x1 + x2) / 2, (y1 + y2) / 2, "extend")
        return line(round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1),
                    dash="3 4", sw=1.35, marker="arrow-open", stroke=RED)

    s.append(extend(user_ucs["kill"][0]))
    s.append(extend(user_ucs["shell"][0]))

    # paint the labels last, haloed in the page colour
    for lb in deconflict(uc_labels):
        kind = lb["kind"]
        s.append(text(round(lb["x"], 1), round(lb["y"], 1), f"«{kind}»",
                      size=11, fill=MAUVE if kind == "include" else RED,
                      weight="600", anchor=lb["anchor"], style="italic",
                      halo=PAPER))

    # ---- legend
    s.append(legend(64, 262, 320, [
        ("ellipse", "use case"),
        ("assoc", "association — actor takes part"),
        ("dashed", "«include» — base → required step", MAUVE),
        ("return", "«extend» — option → base case", RED),
        ("planned", "planned for v2, not built"),
    ]))

    s.append(caption(64, 1744,
                     "«include» points from the base use case to behaviour that "
                     "always runs. «extend» points the other way: from the "
                     "optional case to the one it interrupts."))
    s.append(caption(64, 1766,
                     "Consent is «extend» because it only appears in assist mode "
                     "for kill, throttle, close and shell_run — in act mode "
                     "shell_run still asks."))
    s.append(caption(64, 1788,
                     "Read-only cases (inspect, audit, status) never reach "
                     "Enforce policy as a gate; observe mode allows them and "
                     "denies the rest."))
    s.append("</svg>\n")
    return "".join(s), w, h




# ===========================================================================
# Figure 4.4 - Class diagram
# ===========================================================================

ROW = 17.0          # line height inside a compartment
PAD = 11.0          # compartment padding


def class_h(attrs, methods, *, stereo="") -> float:
    """Height of a class box. Empty compartments are omitted, not drawn blank."""
    h = 34.0 + (13.0 if stereo else 0.0)
    if attrs:
        h += PAD * 2 + len(attrs) * ROW
    if methods:
        h += PAD * 2 + len(methods) * ROW
    return h


def class_box(x, y, name, attrs, methods, *, w=250, accent=HEADER, stereo="",
              italic=False) -> str:
    h = class_h(attrs, methods, stereo=stereo)
    hh = 34.0 + (13.0 if stereo else 0.0)
    out = [rect(x, y, w, h, WHITE, stroke=LINE, sw=1.25, r=5, shadow=True)]
    # header band
    out.append(f'<path d="M {x} {y + 5} Q {x} {y} {x + 5} {y} L {x + w - 5} {y} '
               f'Q {x + w} {y} {x + w} {y + 5} L {x + w} {y + hh} L {x} {y + hh} Z" '
               f'fill="{accent}"/>')
    ty = y + 20
    if stereo:
        out.append(text(x + w / 2, ty, f"«{stereo}»", size=10.5, fill="#C9CEDC",
                        anchor="middle", style="italic"))
        ty += 17
    out.append(text(x + w / 2, ty + 2, name, size=14, fill=WHITE, weight="700",
                    anchor="middle", style="italic" if italic else ""))
    cy = y + hh
    for block in (attrs, methods):
        if not block:
            continue
        out.append(line(x, cy, x + w, cy, stroke=LINE, sw=1.1))
        yy = cy + PAD + 11
        for item in block:
            out.append(text(x + 11, yy, item, size=11, fill=INK, family=MONO))
            yy += ROW
        cy += PAD * 2 + len(block) * ROW
    return "".join(out)


def rel(pts, kind="assoc", *, label="", mult_start="", mult_end="",
        label_at=0.5) -> str:
    """Orthogonal relationship through a list of (x, y) points."""
    d = f"M {pts[0][0]} {pts[0][1]}" + "".join(
        f" L {p[0]} {p[1]}" for p in pts[1:])
    style = {
        "assoc":   dict(dash=None, marker="", marker_start=""),
        "arrow":   dict(dash=None, marker="arrow-open", marker_start=""),
        "compose": dict(dash=None, marker="", marker_start="diamond-filled"),
        "depend":  dict(dash="7 5", marker="arrow-open", marker_start=""),
        "inherit": dict(dash=None, marker="tri-empty", marker_start=""),
    }[kind]
    out = [path(d, sw=1.2, **style)]
    # Labels and multiplicities go to _SINK when a figure has opened one, so
    # they can be deconflicted and painted after every connector is drawn.
    # Otherwise they are emitted inline.
    def emit(tx, ty, s_, *, family=None, style="", anchor="middle"):
        if _SINK is not None:
            _SINK.append({"x": tx, "y": ty, "text": s_, "family": family,
                          "style": style, "anchor": anchor})
        else:
            out.append(text(tx, ty, s_, size=10.5, fill=MUTED, family=family,
                            anchor=anchor, style=style, halo=PAPER))

    if label:
        i = max(1, int(len(pts) * label_at))
        (x1, y1), (x2, y2) = pts[i - 1], pts[min(i, len(pts) - 1)]
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        emit(mx, my - 7, label, style="italic")
    for mult, (px, py), sign in ((mult_start, pts[0], 1),
                                 (mult_end, pts[-1], -1)):
        if not mult:
            continue
        # Nudge along the first/last segment so the marker sits beside the
        # line end rather than inside the box it attaches to.
        (ax, ay) = pts[1] if sign == 1 else pts[-2]
        horiz = abs(ax - px) > abs(ay - py)
        tx = px + (14 if horiz and ax > px else -14 if horiz else 11)
        ty = py + (-8 if horiz else (16 if ay > py else -10))
        emit(tx, ty, mult, family=MONO,
             anchor="middle" if horiz else "start")
    return "".join(out)


def class_diagram() -> tuple[str, int, int]:
    # The legend is 4 rows (34 + 4*24 = 130px) starting at y=1450, so the
    # canvas has to clear 1580 or its bottom border is cut off.
    w, h = 2080, 1614
    s = [svg_head(w, h, "SynapseOS class diagram")]
    s.append(title_block(
        64, 58, "SYNAPSEOS  ·  FIGURE 4.4", "Class diagram — session assistant",
        "Python package usr/lib/synapseos/synapseos. Attributes and operations "
        "are taken from the running code."))

    # ---- client tier ------------------------------------------------------
    s.append(class_box(
        76, 212, "Overlay",
        ["- client: CoreClient", "- pending_consent: str", "- recording: bool"],
        ["+ toggle()", "+ show_centered()", "- _ask(text)", "- _decide(allow)",
         "- _mic_down() / _mic_up()"],
        w=258, accent=MAUVE, stereo="PySide6 UI"))

    s.append(class_box(
        386, 212, "CoreClient",
        ["- path: Path", "- timeout: float = 120.0", "- _sock: socket",
         "- _next_id: int"],
        ["+ connect(start=True)", "+ close()", "+ call(method, params)",
         "+ __enter__() / __exit__()"],
        w=272, accent=BLUE))

    s.append(class_box(
        710, 212, "mcp",
        ["PROTOCOL = 2024-11-05", "SERVER_NAME = synapseos"],
        ["+ read_message(fp)", "+ write_message(fp, payload, framed)",
         "+ detect_framing(line)", "+ tool_spec(name, description, ...)"],
        w=300, accent="#4A5170", stereo="module"))

    # ---- core ------------------------------------------------------------
    core_y = 512
    s.append(class_box(
        386, core_y, "Core",
        ["+ cfg: Config", "+ policy: Policy", "+ sampler: Sampler",
         "+ tools: ToolBroker", "+ planner: Planner"],
        ["+ handle(req, emit)", "+ snapshot_text(limit=12)", "+ set_mode(mode)",
         "+ set_paused(paused)", "+ set_key(key)", "+ sampler_loop()"],
        w=272, accent=TEAL))

    # ---- collaborator tier -----------------------------------------------
    col_y = 848
    s.append(class_box(
        76, col_y, "Planner",
        ["- cfg: Config", "- tools: ToolBroker", "MAX_STEPS = 8"],
        ["+ ask(text, snapshot, on_event)"],
        w=258, accent=BLUE))

    s.append(class_box(
        386, col_y, "Policy",
        ["- cfg: Config", "- pending: dict[str, Pending]",
         "- _grants: set[str]", "+ mode: str", "+ paused: bool"],
        ["+ check(tool, args) : Decision", "+ status()", "+ take(consent_id)",
         "+ remember(grant)"],
        w=272, accent=RED))

    s.append(class_box(
        710, col_y, "ToolBroker",
        ["- core: Core", "+ specs: list", "- _handlers: dict"],
        ["+ call(name, args, skip_consent)", "+ xai_tools()",
         "+ apps_launch / focus / close", "+ proc_kill / proc_throttle",
         "+ browser_navigate / shell_run", "- _gate(tool, args, summary)"],
        w=300, accent=PEACH))

    s.append(class_box(
        1062, col_y, "Sampler",
        ["- procfs: Path", "- db_path: Path", "- _procs: list[Process]"],
        ["+ tick(now) : list[Process]", "+ grouped(windows_by_pid)",
         "+ refresh_apps()", "+ spark(key)", "+ first_seen(key)"],
        w=272, accent=TEAL))

    # ---- config tier -----------------------------------------------------
    cfg_y = 1210
    s.append(class_box(
        76, cfg_y, "Config",
        ["+ model: ModelConfig", "+ policy: PolicyConfig",
         "+ overlay: OverlayConfig"],
        ["+ api_key()", "+ has_key()"],
        w=258, accent="#4A5170", stereo="dataclass"))

    s.append(class_box(
        386, cfg_y, "ModelConfig",
        ["+ provider: str = xai", "+ base_url: str",
         "+ model: str = grok-4.6", "+ api_key: str"],
        [], w=250, accent="#4A5170", stereo="dataclass"))

    s.append(class_box(
        666, cfg_y, "PolicyConfig",
        ["+ mode: str = assist", "+ paused: bool = False"],
        [], w=230, accent="#4A5170", stereo="dataclass"))

    s.append(class_box(
        926, cfg_y, "OverlayConfig",
        ["+ hotkey: str = Meta+S"],
        [], w=214, accent="#4A5170", stereo="dataclass"))

    s.append(class_box(
        1170, cfg_y, "Decision",
        ["+ allow: bool", "+ needs_consent: bool", "+ consent_id: str",
         "+ summary: str", "+ error: str", "+ reason: str"],
        ["+ denied(error, reason)"],
        w=234, accent=RED, stereo="dataclass"))

    s.append(class_box(
        1434, cfg_y, "Pending",
        ["+ id: str", "+ tool: str", "+ arguments: dict", "+ summary: str",
         "+ created: float", "+ grant_key: str"],
        [], w=222, accent=RED, stereo="dataclass"))

    # ---- perception dataclasses ------------------------------------------
    s.append(class_box(
        1370, 212, "Process",
        ["+ pid: int", "+ comm: str", "+ state: str", "+ ppid: int",
         "+ cpu_pct: float", "+ rss_kb: int", "+ cmdline: list"],
        ["+ ticks()", "+ to_dict(spark)"],
        w=234, accent="#2F6F63", stereo="dataclass"))

    s.append(class_box(
        1638, 212, "AppGroup",
        ["+ key: str", "+ name: str", "+ desktop_id: str", "+ pids: list[int]",
         "+ cpu_pct: float", "+ rss_kb: int", "+ elapsed_sec: float",
         "+ windows: list[str]"],
        ["+ to_dict()"],
        w=250, accent="#2F6F63", stereo="dataclass"))

    s.append(class_box(
        1370, 552, "DesktopApp",
        ["+ id: str", "+ name: str", "+ exec: str", "+ icon: str",
         "+ wmclass: str", "+ nodisplay: bool"],
        ["+ to_dict()"],
        w=234, accent="#2F6F63", stereo="dataclass"))

    s.append(class_box(
        1638, 552, "Window",
        ["+ id: str", "+ title: str", "+ app_id: str", "+ pid: int",
         "+ focused: bool", "+ desktop: str"],
        ["+ to_dict()"],
        w=250, accent="#2F6F63", stereo="dataclass"))

    # ---- exception hierarchy ---------------------------------------------
    ex_x, ex_y = 1690, 858
    s.append(class_box(ex_x, ex_y, "Exception", [], [], w=198,
                       accent="#5C637A", stereo="Python", italic=True))
    ex_children = [
        ("ToolError", ["+ reason: str"]),
        ("ConsentNeeded", ["+ consent_id: str", "+ summary: str"]),
        ("PlannerError", []),
        ("ClientError", []),
        ("RpcError", ["+ code: int", "+ message: str"]),
    ]
    yy = ex_y + 96
    spine = ex_x - 26
    for name, attrs in ex_children:
        s.append(class_box(ex_x, yy, name, attrs, [], w=198, accent=RED))
        ch = class_h(attrs, [])
        s.append(rel([(ex_x - 2, yy + ch / 2), (spine, yy + ch / 2),
                      (spine, ex_y + 34), (ex_x - 4, ex_y + 34)], "inherit"))
        yy += ch + 22

    # ---- relationships ---------------------------------------------------
    # Collect every rel() label in a sink so they can be spread apart and
    # painted after the connectors, instead of being overdrawn by them.
    global _SINK
    _SINK = []

    # Box extents, so routes are derived rather than guessed. A connector may
    # cross another connector, but must never pass through a box.
    #                  left   top    right  bottom  centre-x
    PLANNER = (76, 848, 334, 848 + class_h(["a"] * 3, ["a"]), 205)
    POLICY = (386, 848, 658, 848 + class_h(["a"] * 5, ["a"] * 4), 522)
    BROKER = (710, 848, 1010, 848 + class_h(["a"] * 3, ["a"] * 6), 860)
    SAMPLER = (1062, 848, 1334, 848 + class_h(["a"] * 3, ["a"] * 5), 1198)
    PROCESS_BOT = 212 + class_h(["a"] * 7, ["a"] * 2)
    APPGROUP_BOT = 212 + class_h(["a"] * 8, ["a"])
    core_bottom = core_y + class_h(["a"] * 5, ["a"] * 6)
    client_bottom = 212 + class_h(["a"] * 4, ["a"] * 4)
    mcp_bottom = 212 + class_h(["a"] * 2, ["a"] * 4)

    # Overlay -> CoreClient -> Core
    s.append(rel([(334, 300), (386, 300)], "arrow", label="uses"))
    s.append(rel([(522, client_bottom), (522, core_y)], "depend",
                 label="UNIX socket"))
    s.append(rel([(860, mcp_bottom), (860, core_y + 60), (658, core_y + 60)],
                 "depend", label="framing"))

    # Core composes its five collaborators through a shared bus
    bus = 800
    s.append(rel([(522, core_bottom), (522, bus)], "assoc"))
    for cx in (PLANNER[4], POLICY[4], BROKER[4], SAMPLER[4]):
        s.append(rel([(522, bus), (cx, bus), (cx, col_y)], "compose",
                     mult_end="1"))
    # Core -> Config, routed down the left margin
    s.append(rel([(360, core_y + 60), (46, core_y + 60), (46, cfg_y + 40),
                  (76, cfg_y + 40)], "compose", mult_end="1"))

    # Planner -> ToolBroker. Policy sits between them, so this dips below
    # both boxes instead of cutting through Policy.
    under = max(POLICY[3], BROKER[3]) + 49
    s.append(rel([(PLANNER[4], PLANNER[3]), (PLANNER[4], under),
                  (BROKER[4], under), (BROKER[4], BROKER[3])], "arrow",
                 label="calls"))
    # ToolBroker gated by Policy — adjacent boxes, direct line
    s.append(rel([(710, col_y + 108), (658, col_y + 108)], "arrow",
                 label="gated by"))

    # Policy creates Pending and Decision
    s.append(rel([(470, POLICY[3]), (470, 1152), (1287, 1152),
                  (1287, cfg_y)], "depend", label="«create»"))
    s.append(rel([(600, POLICY[3]), (600, 1180), (1545, 1180),
                  (1545, cfg_y)], "depend", label="«create»", label_at=0.7))

    # Config composes the three config dataclasses
    cfg_bottom = cfg_y + class_h(["a"] * 3, ["a"] * 2)
    for cx in (511, 781, 1033):
        s.append(rel([(205, cfg_bottom), (205, cfg_bottom + 34),
                      (cx, cfg_bottom + 34), (cx, cfg_bottom)], "compose",
                     mult_end="1"))

    # Perception. Sampler samples Process, matches DesktopApp and reads
    # Window titles; AppGroup rolls Processes up by pid.
    s.append(rel([(SAMPLER[4], col_y), (SAMPLER[4], 800), (1487, 800),
                  (1487, PROCESS_BOT)], "arrow", mult_end="*",
                 label="samples", label_at=0.5))
    # label_at=0.25 puts "matches" on the first, lower segment — the midpoint
    # of its vertical leg would land in the same corridor as "samples".
    s.append(rel([(1334, 900), (1352, 900), (1352, 720), (1370, 720)],
                 "arrow", label="matches", label_at=0.25))
    s.append(rel([(1334, 1000), (1618, 1000), (1618, 700), (1638, 700)],
                 "arrow", label="reads", label_at=0.5))
    # AppGroup.pids groups Process; AppGroup.windows holds titles (str),
    # not Window objects, so there is no association to Window here.
    s.append(rel([(1638, 320), (1604, 320)], "arrow", label="groups",
                 mult_end="1..*"))

    # paint the collected labels on top of the connectors, spread apart
    for lb in deconflict(_SINK, bw=68.0, bh=15.0):
        s.append(text(round(lb["x"], 1), round(lb["y"], 1), lb["text"],
                      size=10.5, fill=MUTED, family=lb["family"],
                      anchor=lb["anchor"], style=lb["style"], halo=PAPER))
    _SINK = None

    # ---- legend ----------------------------------------------------------
    s.append(legend(76, 1450, 640, [
        ("compose", "composition — Core owns Planner, Policy, ToolBroker, "
                    "Sampler and Config for its lifetime"),
        ("arrow", "association — a class holds and calls another"),
        ("dashed", "dependency — «create», or a call over the UNIX socket"),
        ("inherit", "inheritance — the five exception types raised by the "
                    "package"),
    ]))
    s.append(caption(760, 1476,
                     "Empty compartments are omitted: a box with no attribute "
                     "or operation rows has none in the source."))
    s.append(caption(760, 1498,
                     "Multiplicity 1 marks the single instance Core builds at "
                     "start-up; * marks the sampled collections."))
    s.append(caption(760, 1520,
                     "Overlay reaches Core only through CoreClient over "
                     "$XDG_RUNTIME_DIR/synapseos.sock — never by import."))
    s.append("</svg>\n")
    return "".join(s), w, h




# ===========================================================================
# Figure 4.5 - Sequence diagram
# ===========================================================================

def lifeline(x, y, name, sub, accent, *, top=56, bottom=1418,
             actor=False) -> str:
    out = []
    if actor:
        out.append(stick(x, y + 6, name, sub))
    else:
        bw_ = 176
        out.append(rect(x - bw_ / 2, y - 26, bw_, top, WHITE, stroke=LINE,
                        sw=1.3, r=7, shadow=True))
        out.append(rect(x - bw_ / 2, y - 26, bw_, 4.5, accent, stroke="none",
                        sw=0, r=2))
        out.append(text(x, y + 2, name, size=13.5, weight="700",
                        anchor="middle", family=MONO))
        out.append(text(x, y + 20, sub, size=10.5, fill=MUTED,
                        anchor="middle"))
    out.append(line(x, y + (52 if actor else top - 26), x, bottom,
                    stroke=FAINT, sw=1.3, dash="6 6"))
    return "".join(out)


def activation(x, y1, y2, accent=MAUVE) -> str:
    return rect(x - 6, y1, 12, y2 - y1, WHITE, stroke=accent, sw=1.2, r=2)


def msg(y, x1, x2, label, *, dashed=False, note="") -> str:
    """One message arrow. Labels are haloed because they cross lifelines."""
    d = "5 4" if dashed else None
    back = x2 < x1
    out = [line(x1, y, x2, y, dash=d, sw=1.3, marker="arrow-open",
                stroke=MUTED if dashed else LINE)]
    mx = (x1 + x2) / 2
    out.append(text(mx, y - 9, label, size=11.5,
                    fill=MUTED if dashed else INK,
                    weight="500" if dashed else "600", anchor="middle",
                    family=MONO, style="italic" if back and dashed else "",
                    halo=PAPER))
    if note:
        out.append(text(mx, y + 16, note, size=10.5, fill=MUTED,
                        anchor="middle", style="italic", halo=PAPER))
    return "".join(out)


# A self-message occupies this much vertical room including its label, so
# callers can space the next message below it instead of guessing.
SELF_H = 30.0
SELF_CLEAR = 62.0


def self_msg(y, x, label, *, h=SELF_H, w=64) -> str:
    return "".join([
        path(f"M {x} {y} L {x + w} {y} L {x + w} {y + h} L {x + 5} {y + h}",
             sw=1.3, marker="arrow-open"),
        text(x + w + 12, y + h - 6, label, size=11.5, weight="600",
             family=MONO, halo=PAPER),
    ])


# Height of a fragment's tag pennant. The first message inside a fragment
# has to start below this or its label lands on top of the tag caption.
FRAG_TAG_H = 26.0


def fragment(x, y, fw, fh, kind, label) -> str:
    tag_w = 20 + len(kind) * 8
    return "".join([
        rect(x, y, fw, fh, "none", stroke=MAUVE, sw=1.2, r=4),
        f'<path d="M {x} {y} L {x + tag_w} {y} L {x + tag_w} {y + 18} '
        f'L {x + tag_w - 12} {y + 26} L {x} {y + 26} Z" fill="{WHITE}" '
        f'stroke="{MAUVE}" stroke-width="1.2"/>',
        text(x + 9, y + 18, kind, size=11, fill=MAUVE, weight="700"),
        # The caption sits outside the pennant, directly over the lifelines,
        # so it needs a halo or the dashed lines cut through the glyphs.
        text(x + tag_w + 12, y + 18, label, size=11, fill=MAUVE,
             style="italic", halo=PAPER),
    ])


def sequence_diagram() -> tuple[str, int, int]:
    # The flow is built first and the canvas is sized to fit it. Sizing the
    # other way round is what puts the footer on top of the last message
    # whenever a note or a step is added above.
    w = 2080
    ll_y = 214
    lls = [
        ("Desktop User", "", INK, 132, True),
        ("Overlay", "PySide6 + CoreClient", MAUVE, 352, False),
        ("Core", "synapse-core", TEAL, 610, False),
        ("Planner", "xAI loop", BLUE, 840, False),
        ("SpaceXAI", "grok-4.6", RED, 1062, False),
        ("ToolBroker", "typed tools", PEACH, 1300, False),
        ("Policy", "the gate", RED, 1530, False),
        ("Session", "Hyprland · signals", GREEN, 1748, False),
        ("Audit", "JSONL", GREEN, 1948, False),
    ]
    X = {name: x for name, _sub, _accent, x, _actor in lls}

    # Messages are laid out by a cursor rather than hardcoded y values: a
    # note or a self-message changes the room the next arrow needs, and
    # fixed numbers silently collide the moment any line above is edited.
    body: list[str] = []
    frags: list[str] = []
    acts: list[str] = []
    y = 300.0

    def M(a, b, label, *, dashed=False, note="", gap=38.0):
        nonlocal y
        body.append(msg(y, X[a] + (8 if X[b] > X[a] else -8),
                        X[b] + (-8 if X[b] > X[a] else 8), label,
                        dashed=dashed, note=note))
        y += gap + (22.0 if note else 0.0)

    def S(who, label, *, w=64):
        nonlocal y
        body.append(self_msg(y, X[who] + 8, label, w=w))
        y += SELF_CLEAR

    # Actor arrows stop short of the stick figure rather than at its centre.
    def U(to_user, label, *, dashed=False, note="", gap=38.0):
        nonlocal y
        x_user = X["Desktop User"] + 22
        x_ov = X["Overlay"] - 8
        body.append(msg(y, x_ov if to_user else x_user,
                        x_user if to_user else x_ov, label, dashed=dashed,
                        note=note))
        y += gap + (22.0 if note else 0.0)

    ov_start = y - 14
    U(False, "\"close the runaway build\"", note="Super+S opens the overlay")
    core_start = y - 14
    M("Overlay", "Core", "call(\"ask\", {text})",
      note="JSON-RPC over $XDG_RUNTIME_DIR/synapseos.sock")
    M("Core", "Audit", "record(\"ask\", text)", dashed=True)
    S("Core", "snapshot_text()  ·  Sampler.grouped()")
    plan_start = y - 14
    M("Core", "Planner", "ask(text, snapshot, on_event)")

    # ---- loop: the planner's function-calling loop.
    # After opening a fragment the cursor has to clear the tag pennant, or
    # the first message's label prints on top of the fragment caption.
    loop_top = y - 14
    y += FRAG_TAG_H + 14
    M("Planner", "SpaceXAI", "POST /responses",
      note="system prompt + snapshot + 19 tool specs")
    M("SpaceXAI", "Planner", "function_call proc_kill{pid, signal}",
      dashed=True)
    tb_start = y - 14
    M("Planner", "ToolBroker", "call(\"proc_kill\", args)")
    M("ToolBroker", "Policy", "check(\"proc_kill\", args)")
    S("Policy", "is_protected(comm, pid)?", w=54)
    M("Policy", "ToolBroker", "Decision(needs_consent)", dashed=True)
    tb_end = y - 24
    M("ToolBroker", "Planner", "needs_consent  ·  ConsentNeeded", dashed=True)
    plan_end = y - 24
    M("Planner", "Overlay", "synapse/event consent{id, summary}", dashed=True,
      note="the planner returns here — no tool has run yet")
    loop_bot = y - 22
    frags.append(fragment(X["Overlay"] - 112, loop_top,
                          X["Policy"] + 112 - (X["Overlay"] - 112),
                          loop_bot - loop_top, "loop",
                          "step < MAX_STEPS = 8, until a tool needs consent"))

    # ---- opt: the consent round trip (disjoint from the loop above, because
    # the planner has already returned)
    y = loop_bot + 44
    opt1_top = y - 14
    y += FRAG_TAG_H + 14
    U(True, "\"Kill make (pid 4821)?\"", dashed=True)
    U(False, "Allow  ·  remember")
    M("Overlay", "Core", "call(\"consent\", {id, allow, remember})")
    M("Core", "Policy", "take(consent_id) → Pending")
    tb2_start = y - 14
    M("Core", "ToolBroker", "call(tool, args + _confirmed, skip_consent=True)")
    M("ToolBroker", "Session", "SIGTERM → pid 4821")
    M("Session", "ToolBroker", "ok", dashed=True)
    M("ToolBroker", "Audit", "record(\"tool\", ok=True)", dashed=True)
    tb2_end = y - 24
    M("Core", "Audit", "record(\"consent\", allowed)", dashed=True)
    opt1_bot = y - 22
    frags.append(fragment(X["Desktop User"] - 68, opt1_top,
                          X["Audit"] + 62 - (X["Desktop User"] - 68),
                          opt1_bot - opt1_top, "opt",
                          "mode = assist and the tool mutates the session"))

    # ---- opt: continue the original utterance
    y = opt1_bot + 44
    opt2_top = y - 14
    y += FRAG_TAG_H + 14
    plan2_start = y - 14
    M("Core", "Planner", "ask(continue_text + \"user allowed …\")")
    M("Planner", "SpaceXAI", "POST /responses")
    M("SpaceXAI", "Planner", "final assistant text", dashed=True)
    plan2_end = y - 24
    M("Planner", "Core", "{status: done, text, executed}", dashed=True)
    opt2_bot = y - 22
    frags.append(fragment(X["Core"] - 104, opt2_top,
                          X["SpaceXAI"] + 104 - (X["Core"] - 104),
                          opt2_bot - opt2_top, "opt",
                          "the client sent continue_text"))

    y = opt2_bot + 42
    core_end = y - 24
    M("Core", "Overlay", "JSON-RPC result", dashed=True)
    ov_end = y - 24
    U(True, "\"Stopped make. CPU back to 4%.\"", dashed=True)
    flow_bot = y

    # activation bars, derived from the cursor positions captured above
    acts.append(activation(X["Overlay"], ov_start, ov_end, MAUVE))
    acts.append(activation(X["Core"], core_start, core_end, TEAL))
    acts.append(activation(X["Planner"], plan_start, plan_end, BLUE))
    acts.append(activation(X["Planner"], plan2_start, plan2_end, BLUE))
    acts.append(activation(X["ToolBroker"], tb_start, tb_end, PEACH))
    acts.append(activation(X["ToolBroker"], tb2_start, tb2_end, PEACH))

    # ---- assemble, sizing the canvas to the flow that was just built
    notes = [
        "If the user denies, Policy drops the Pending entry and no tool runs — "
        "the planner never regains control over that call.",
        "In observe mode the run stops at Policy.check. In act mode kill and "
        "throttle skip the consent round trip, but shell_run still asks.",
        "Ctrl+Alt+S sets paused, and then every mutating tool is denied at "
        "Policy.check regardless of the mode.",
        "SpaceXAI only ever receives the snapshot text and returns a tool name "
        "with arguments; it never touches /proc, Hyprland or a shell.",
    ]
    ll_bottom = flow_bot + 16
    foot = ll_bottom + 46
    legend_h = 34 + 2 * 24
    h = int(foot + max(legend_h, 26 + len(notes) * 22) + 34)

    s = [svg_head(w, h, "SynapseOS sequence diagram")]
    s.append(title_block(
        64, 58, "SYNAPSEOS  ·  FIGURE 4.5",
        "Sequence diagram — a destructive request end to end",
        "\"close the runaway build\" in assist mode: the model proposes, the "
        "user consents, local code acts."))
    for name, sub, accent, x, is_actor in lls:
        s.append(lifeline(x, ll_y, name, sub, accent, actor=is_actor,
                          bottom=ll_bottom))
    # Activations first, then fragments, then the messages. Order matters:
    # a fragment caption crosses the lifelines and their activation bars, so
    # it has to be painted after them for its halo to do anything.
    s.extend(acts)
    s.extend(frags)
    s.extend(body)

    s.append(legend(64, foot, 700, [
        ("solid-arrow", "synchronous call"),
        ("seq-return", "return value, or an event streamed to the client",
         MUTED),
    ], title="Notation"))
    for i, note in enumerate(notes):
        s.append(caption(800, foot + 26 + i * 22, note))
    s.append("</svg>\n")
    return "".join(s), w, h




# ===========================================================================
# Writer
# ===========================================================================

BUILDERS = {
    "system-architecture": system_architecture,
    "assistant-architecture": assistant_architecture,
    "use-case": use_case_diagram,
    "class-diagram": class_diagram,
    "sequence": sequence_diagram,
}

TITLES = {
    "system-architecture": "SynapseOS System Architecture",
    "assistant-architecture": "SynapseOS Assistant Runtime",
    "use-case": "SynapseOS Use Case Diagram",
    "class-diagram": "SynapseOS Class Diagram",
    "sequence": "SynapseOS Sequence Diagram",
}


def chromium_bin() -> str | None:
    for name in ("chromium", "google-chrome-stable", "chromium-browser",
                 "google-chrome"):
        from shutil import which
        if which(name):
            return name
    return None


def shoot(stem: str, w: int, h: int, scale: int = 2) -> bool:
    """Rasterise the HTML at `scale`x with headless chromium."""
    binary = chromium_bin()
    if binary is None:
        print("  ! no chromium on PATH — skipping PNG", file=sys.stderr)
        return False
    png = OUT / f"{stem}.png"
    cmd = [
        binary, "--headless", "--disable-gpu", "--hide-scrollbars",
        "--no-sandbox", "--force-color-profile=srgb",
        "--force-device-scale-factor=" + str(scale),
        f"--screenshot={png}",
        f"--window-size={w},{h}",
        f"--virtual-time-budget=4000",
        (OUT / f"{stem}.html").as_uri(),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if res.returncode != 0 or not png.exists():
        print(f"  ! chromium failed for {stem}: {res.stderr[-400:]}",
              file=sys.stderr)
        return False
    return True


def write_all(png: bool = False) -> None:
    for stem, build in BUILDERS.items():
        svg, w, h = build()
        (OUT / f"{stem}.svg").write_text(svg, encoding="utf-8")
        (OUT / f"{stem}.html").write_text(
            html_wrap(svg, w, h, TITLES[stem]), encoding="utf-8")
        note = f"{w}x{h}"
        if png:
            ok = shoot(stem, w, h)
            note += f"  ->  png {w * 2}x{h * 2}" if ok else "  (png failed)"
        print(f"  wrote {stem}.svg / .html   {note}")


if __name__ == "__main__":
    write_all(png="--png" in sys.argv)
