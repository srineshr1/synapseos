#!/usr/bin/env python3
"""Build the shareable figure-set page, embedding each SVG as a data URI.

The SVGs are embedded base64 rather than inlined: every figure defines its own
<defs> with the same marker ids ("arrow", "shadow", ...), and inlining five of
them in one document would make url(#arrow) resolve to whichever came first.

    python3 build_page.py        # writes figure-set.html
"""

from __future__ import annotations

import base64
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "figure-set.html"

FIGURES = [
    dict(
        stem="system-architecture",
        num="4.1",
        kind="Block diagram",
        title="System architecture",
        blurb="Where the assistant actually sits. Three interaction clients "
              "talk to one session service, and that service reaches the "
              "desktop, userspace and kernel only through typed tools.",
        points=[
            ("Clients", "Super+S overlay, <code>synapsectl</code>, and an MCP "
                        "server that Claude Code or Codex can attach to."),
            ("Service", "<code>synapse-core.service</code> — one process per "
                        "graphical session, a UNIX socket, no root."),
            ("Planned", "Scheduler and the polkit helper are drawn as future "
                        "scope."),
        ],
    ),
    dict(
        stem="assistant-architecture",
        num="4.2",
        kind="Runtime view",
        title="Assistant runtime",
        blurb="How one request travels. Five stages carry it out to the model, "
              "then it comes back down a local execution path that the model "
              "is not on.",
        points=[
            ("Proposes", "The planner turns your sentence into a named tool "
                         "call with arguments. That is all the model returns."),
            ("Decides", "<code>Policy.check</code> gates every mutation "
                        "against the current mode and the protected set."),
            ("Acts", "Local code launches, focuses, throttles or signals — and "
                     "appends every step to the audit log."),
        ],
    ),
    dict(
        stem="use-case",
        num="4.3",
        kind="UML use case",
        title="Use case diagram",
        blurb="Who can do what. Actors sit outside the system boundary, and "
              "every association is drawn straight to the case it belongs to "
              "rather than to a shared rail.",
        points=[
            ("«include»", "Behaviour that always runs — asking always plans, "
                          "speaking always transcribes first."),
            ("«extend»", "Points the other way: the consent prompt interrupts "
                         "kill, throttle, close and <code>shell_run</code>."),
            ("Read-only", "Inspect, audit and status never need the gate; "
                          "<code>observe</code> mode allows exactly these."),
        ],
    ),
    dict(
        stem="class-diagram",
        num="4.4",
        kind="UML class",
        title="Class diagram",
        blurb="The Python package behind the service, taken from the running "
              "code. <code>Core</code> composes five collaborators; perception "
              "dataclasses and the exception hierarchy sit either side.",
        points=[
            ("Composition", "<code>Core</code> owns Planner, Policy, "
                            "ToolBroker, Sampler and Config for its lifetime."),
            ("Perception", "<code>Sampler</code> samples <code>Process</code> "
                           "from <code>/proc</code> and rolls it into "
                           "<code>AppGroup</code>."),
            ("Compartments", "A box with no attribute or operation rows has "
                             "none in the source — nothing is padded out."),
        ],
    ),
    dict(
        stem="sequence",
        num="4.5",
        kind="UML sequence",
        title="Sequence diagram",
        blurb="A destructive request end to end, in <code>assist</code> mode. "
              "The planner proposes, Policy demands consent, you allow it, and "
              "only then does local code send the signal.",
        points=[
            ("loop", "The planner's function-calling loop, capped at "
                     "<code>MAX_STEPS = 8</code>, ends when a tool needs "
                     "consent."),
            ("Interrupt", "No tool has run when the consent prompt appears. "
                          "Deny it and nothing happens at all."),
            ("Audit", "The tool call and the consent decision are both "
                      "recorded before the reply comes back."),
        ],
    ),
]


def data_uri(path: Path) -> str:
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:image/svg+xml;base64,{b64}"


CSS = """
*, *::before, *::after { box-sizing: border-box; }

/* Light is the complete palette. The dark blocks below redefine only these
   tokens, so no component ever reads a colour that exists in one theme. */
:root {
  --ground:      #F2F1F4;
  --surface:     #FFFFFF;
  --plate:       #FBFAF8;
  --ink:         #1E2030;
  --ink-soft:    #3D4256;
  --muted:       #5C637A;
  --faint:       #8A90A4;
  --rule:        #DEDCE5;
  --rule-soft:   #EAE8EF;
  --accent:      #7C5CBF;
  --accent-weak: #EFE9FA;
  --amber:       #8A6414;
  --amber-weak:  #F7EFD8;
  --amber-rule:  #DEC48A;
  --shadow:      0 1px 2px rgba(30, 32, 48, .05), 0 8px 24px -12px rgba(30, 32, 48, .16);
}

@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --ground:      #13141B;
    --surface:     #1B1D26;
    --plate:       #F4F3F0;
    --ink:         #E9E8EF;
    --ink-soft:    #C3C5D2;
    --muted:       #979CAE;
    --faint:       #6E7488;
    --rule:        #2B2E3B;
    --rule-soft:   #23262F;
    --accent:      #A98CE0;
    --accent-weak: #241E33;
    --amber:       #D9AE55;
    --amber-weak:  #2A2418;
    --amber-rule:  #4A3E22;
    --shadow:      0 1px 2px rgba(0, 0, 0, .4), 0 10px 30px -14px rgba(0, 0, 0, .7);
  }
}

:root[data-theme="dark"] {
  --ground:      #13141B;
  --surface:     #1B1D26;
  --plate:       #F4F3F0;
  --ink:         #E9E8EF;
  --ink-soft:    #C3C5D2;
  --muted:       #979CAE;
  --faint:       #6E7488;
  --rule:        #2B2E3B;
  --rule-soft:   #23262F;
  --accent:      #A98CE0;
  --accent-weak: #241E33;
  --amber:       #D9AE55;
  --amber-weak:  #2A2418;
  --amber-rule:  #4A3E22;
  --shadow:      0 1px 2px rgba(0, 0, 0, .4), 0 10px 30px -14px rgba(0, 0, 0, .7);
}

html { -webkit-text-size-adjust: 100%; scroll-behavior: smooth; }
@media (prefers-reduced-motion: reduce) {
  html { scroll-behavior: auto; }
  * { animation-duration: .01ms !important; transition-duration: .01ms !important; }
}

body {
  margin: 0;
  background: var(--ground);
  color: var(--ink);
  font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI",
               "Noto Sans", "DejaVu Sans", sans-serif;
  font-size: 16px;
  line-height: 1.6;
  -webkit-font-smoothing: antialiased;
}

.mono, code, .eyebrow, .rail-num, .fig-num {
  font-family: ui-monospace, "SF Mono", "DejaVu Sans Mono", "Noto Sans Mono",
               Menlo, Consolas, monospace;
}

code {
  font-size: .875em;
  background: var(--rule-soft);
  border: 1px solid var(--rule);
  border-radius: 4px;
  padding: .08em .34em;
  color: var(--ink-soft);
  word-break: break-word;
}

.shell {
  max-width: 1500px;
  margin: 0 auto;
  padding: 0 32px 96px;
  display: grid;
  grid-template-columns: 208px minmax(0, 1fr);
  gap: 56px;
  align-items: start;
}

/* ---------- masthead ---------- */

.masthead {
  grid-column: 1 / -1;
  padding: 72px 0 34px;
  border-bottom: 2px solid var(--accent);
}

.eyebrow {
  font-size: 12px;
  font-weight: 600;
  letter-spacing: .16em;
  text-transform: uppercase;
  color: var(--accent);
  margin: 0 0 18px;
}

h1 {
  font-size: clamp(34px, 5vw, 52px);
  line-height: 1.04;
  letter-spacing: -.022em;
  font-weight: 700;
  margin: 0 0 18px;
  text-wrap: balance;
  max-width: 20ch;
}

.standfirst {
  font-size: 18px;
  line-height: 1.55;
  color: var(--ink-soft);
  margin: 0;
  max-width: 62ch;
}

.provenance {
  margin: 26px 0 0;
  font-size: 13px;
  color: var(--muted);
  display: flex;
  flex-wrap: wrap;
  gap: 8px 22px;
}

/* ---------- contents rail ---------- */

.rail { position: sticky; top: 28px; }

.rail h2 {
  font-size: 11px;
  font-weight: 600;
  letter-spacing: .15em;
  text-transform: uppercase;
  color: var(--faint);
  margin: 0 0 14px;
}

.rail ol { list-style: none; margin: 0; padding: 0; display: grid; gap: 2px; }

.rail a {
  display: grid;
  grid-template-columns: 34px minmax(0, 1fr);
  gap: 8px;
  align-items: baseline;
  padding: 8px 10px 8px 8px;
  border-radius: 7px;
  border-left: 2px solid transparent;
  text-decoration: none;
  color: var(--ink-soft);
  font-size: 13.5px;
  line-height: 1.35;
  transition: background .14s ease, border-color .14s ease, color .14s ease;
}

.rail a:hover { background: var(--accent-weak); color: var(--ink); border-left-color: var(--accent); }
.rail a:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

.rail-num {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--accent);
  font-variant-numeric: tabular-nums;
}

.rail-foot {
  margin-top: 22px;
  padding-top: 16px;
  border-top: 1px solid var(--rule);
  font-size: 12px;
  line-height: 1.5;
  color: var(--muted);
}

/* ---------- scope panel ---------- */

.scope { display: grid; gap: 18px; grid-template-columns: repeat(2, minmax(0, 1fr)); margin: 44px 0 12px; }

.note {
  background: var(--surface);
  border: 1px solid var(--rule);
  border-radius: 11px;
  padding: 22px 24px;
}

.note.flagged { background: var(--amber-weak); border-color: var(--amber-rule); }

.note h3 {
  font-size: 15.5px;
  font-weight: 700;
  margin: 0 0 9px;
  letter-spacing: -.008em;
}

.note.flagged h3 { color: var(--amber); }

.note p { margin: 0 0 9px; font-size: 14px; line-height: 1.58; color: var(--ink-soft); }
.note p:last-child { margin-bottom: 0; }

.pill {
  display: inline-block;
  font-size: 9.5px;
  font-weight: 700;
  letter-spacing: .1em;
  text-transform: uppercase;
  padding: 2px 8px;
  border-radius: 9px;
  background: var(--amber-weak);
  border: 1px solid var(--amber-rule);
  color: var(--amber);
  vertical-align: 1px;
}

/* ---------- figure plates ---------- */

.plate { margin: 52px 0 0; scroll-margin-top: 24px; }

.plate-head {
  display: flex;
  align-items: baseline;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}

.fig-num {
  font-size: 12.5px;
  font-weight: 700;
  letter-spacing: .06em;
  color: var(--accent);
  font-variant-numeric: tabular-nums;
}

.kind {
  font-size: 11px;
  font-weight: 600;
  letter-spacing: .13em;
  text-transform: uppercase;
  color: var(--faint);
}

.plate h2 {
  font-size: clamp(22px, 2.6vw, 29px);
  line-height: 1.16;
  letter-spacing: -.018em;
  font-weight: 700;
  margin: 0 0 12px;
  width: 100%;
  text-wrap: balance;
}

.plate .blurb {
  margin: 0 0 22px;
  font-size: 15.5px;
  line-height: 1.6;
  color: var(--ink-soft);
  max-width: 68ch;
}

/* The figures carry a light paper ground of their own, so the mount stays
   light in both themes and reads as a printed plate rather than a hole. */
.mount {
  background: var(--plate);
  border: 1px solid var(--rule);
  border-radius: 12px;
  padding: 14px;
  box-shadow: var(--shadow);
  overflow-x: auto;
}

.mount img { display: block; width: 100%; height: auto; border-radius: 5px; }

.reading {
  display: grid;
  gap: 14px 30px;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  margin: 20px 0 0;
  padding: 20px 0 0;
  border-top: 1px solid var(--rule-soft);
}

.reading div { font-size: 13.5px; line-height: 1.55; color: var(--muted); }
.reading dd { margin: 0; }

.reading dt {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: .1em;
  text-transform: uppercase;
  color: var(--ink);
  margin-bottom: 5px;
}

/* ---------- footer ---------- */

.tail {
  grid-column: 1 / -1;
  margin: 72px 0 0;
  padding-top: 26px;
  border-top: 1px solid var(--rule);
  display: grid;
  gap: 26px;
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.tail h3 {
  font-size: 11px;
  font-weight: 600;
  letter-spacing: .15em;
  text-transform: uppercase;
  color: var(--faint);
  margin: 0 0 11px;
}

.tail p { margin: 0 0 8px; font-size: 13.5px; line-height: 1.6; color: var(--muted); }
.tail p:last-child { margin-bottom: 0; }

pre {
  margin: 0;
  padding: 13px 15px;
  background: var(--surface);
  border: 1px solid var(--rule);
  border-radius: 8px;
  overflow-x: auto;
  font-family: ui-monospace, "SF Mono", "DejaVu Sans Mono", "Noto Sans Mono",
               Menlo, Consolas, monospace;
  font-size: 12.5px;
  line-height: 1.65;
  color: var(--ink-soft);
}

/* ---------- responsive ---------- */

@media (max-width: 1080px) {
  .shell { grid-template-columns: minmax(0, 1fr); gap: 0; }
  .rail { position: static; margin: 38px 0 0; }
  .rail ol { grid-auto-flow: column; grid-auto-columns: max-content; overflow-x: auto; gap: 8px; padding-bottom: 6px; }
  .rail a { border-left: 0; border: 1px solid var(--rule); grid-template-columns: max-content; }
  .rail a span:last-child { display: none; }
  .rail a { padding: 7px 12px; }
  .rail-foot { display: none; }
}

@media (max-width: 760px) {
  .shell { padding: 0 20px 72px; }
  .masthead { padding-top: 48px; }
  .scope, .reading, .tail { grid-template-columns: minmax(0, 1fr); }
  .mount img { min-width: 660px; }
}
"""


def build() -> str:
    rail = "".join(
        f'<li><a href="#fig-{f["stem"]}"><span class="rail-num">{f["num"]}</span>'
        f'<span>{f["title"]}</span></a></li>'
        for f in FIGURES
    )

    plates = []
    for f in FIGURES:
        uri = data_uri(HERE / f"{f['stem']}.svg")
        # A <dl> takes div wrappers, but each one still needs dt + dd — bare
        # text after a dt is invalid markup.
        reading = "".join(
            f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in f["points"]
        )
        plates.append(f"""
    <section class="plate" id="fig-{f['stem']}">
      <div class="plate-head">
        <span class="fig-num">FIG {f['num']}</span>
        <span class="kind">{f['kind']}</span>
        <h2>{f['title']}</h2>
      </div>
      <p class="blurb">{f['blurb']}</p>
      <div class="mount">
        <img src="{uri}" alt="{f['title']} — SynapseOS figure {f['num']}"/>
      </div>
      <dl class="reading">{reading}</dl>
    </section>""")

    return f"""<title>SynapseOS Report Figures</title>
<style>{CSS}</style>

<div class="shell">

  <header class="masthead">
    <p class="eyebrow">Major project &middot; Figures 4.1&ndash;4.5</p>
    <h1>SynapseOS report figures</h1>
    <p class="standfirst">
      Five figures for the project report: two architecture views, a use case
      diagram, a class diagram and a sequence diagram. Every box, class and
      message is taken from the code that ships in the ISO, so anything a
      reviewer opens in the repository will match what is drawn here.
    </p>
    <p class="provenance">
      <span class="mono">archiso/airootfs/usr/lib/synapseos/synapseos/</span>
      <span class="mono">docs/GOAL.md</span>
      <span>4,043 lines across 20 modules</span>
    </p>
  </header>

  <nav class="rail" aria-label="Figures">
    <h2>Contents</h2>
    <ol>{rail}</ol>
    <p class="rail-foot">
      Figures are vector, so zoom in for the small type &mdash; nothing is
      rasterised.
    </p>
  </nav>

  <main>
    <div class="scope">
      <div class="note flagged">
        <h3>Planned scope is marked <span class="pill">Planned</span></h3>
        <p>
          A dashed amber outline means the component is not in the current
          build. That covers the <strong>Scheduler</strong> (time and event
          routines, the &ldquo;at 17:30 close the work apps&rdquo; case) and the
          <strong>polkit helper</strong> for Wi-Fi, packages and power.
        </p>
        <p>
          There is no scheduling subsystem in <code>synapse-core</code> and no
          systemd timer for one; the planner is request&ndash;response, capped
          at <code>MAX_STEPS = 8</code>. <code>sys_status</code> reads power and
          network state today but cannot change it.
        </p>
      </div>
      <div class="note">
        <h3>The assistant is not an administrator</h3>
        <p>
          The model never gets a root shell. <code>sudo</code>, <code>su</code>,
          <code>pkexec</code>, <code>doas</code>, <code>passwd</code>,
          <code>chpasswd</code>, <code>visudo</code>, <code>newgrp</code> and
          <code>sg</code> are refused outright. Session verbs run as the user.
        </p>
        <p>
          That constraint is the design, not a gap: the model proposes a typed
          tool call, <code>Policy</code> decides, local code acts, and every
          step lands in an append-only audit log. Figures 4.2 and 4.5 are the
          two that show it.
        </p>
      </div>
    </div>
{"".join(plates)}
  </main>

  <footer class="tail">
    <div>
      <h3>Regenerate</h3>
      <pre>python3 generate.py          # SVG + HTML
python3 generate.py --png    # rasterise at 2&times;
python3 build_page.py        # rebuild this page</pre>
      <p>
        Canvas heights are derived from content, so adding a step to a figure
        grows the page instead of colliding with the footer.
      </p>
    </div>
    <div>
      <h3>Using these in the report</h3>
      <p>
        Prefer the <span class="mono">.svg</span> in LaTeX or Word &mdash; it
        stays sharp at any print size. The <span class="mono">.png</span> files
        are 2&times; (roughly 3,900&ndash;4,200&nbsp;px wide) for slide decks
        that will not take vector art.
      </p>
      <p>
        One detail worth keeping straight if a reviewer asks:
        <code>AppGroup.windows</code> holds window titles, not
        <code>Window</code> objects, which is why Figure 4.4 draws no
        association between them. <code>AppGroup.pids</code> is what groups
        <code>Process</code>.
      </p>
    </div>
  </footer>

</div>
"""


if __name__ == "__main__":
    html = build()
    OUT.write_text(html, encoding="utf-8")
    kb = len(html.encode("utf-8")) / 1024
    print(f"  wrote {OUT.name}  ({kb:.0f} KB, {len(FIGURES)} figures embedded)")
