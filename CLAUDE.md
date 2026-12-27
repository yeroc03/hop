# CLAUDE.md

Notes for an AI agent picking up this repository. The README says what hop is, `docs/language.md` is the
language, `docs/formats.md` what each form holds and loses. The reasoning is in the claude.ai project
"hopper": `claude/hopper-manager/hop.md` (the language), `claude/hopper/exchange.md` (the JSON) and
`claude/hopper/repositories.md` (which repository holds what, and why).

## What hop is

A stack of hoppers read from one form and written as another. It's a library too: hopper-yard is built
on it. It **doesn't** deploy, commit, run Docker or keep anything: that's hopper-yard's.

What a hopper is comes from hopper (`external/hopper`, a git submodule: clone with `--recurse-submodules`),
and only from its spec, `hopper.spec`. `external/hopper/docs/spec.md` and `docs/stack.md` describe it.

```
.hop ──compile──▶              ──print──▶ .hop
.yaml ──read────▶   a .stack   ──write──▶ .yaml (into the one that's there), .json
.json ──────────▶      │
.stack ─────────▶      ▼
.graph ─────────▶  its graph   ──▶ .graph, mermaid, what's wrong with it
```

Every form is read into a `.stack` and written from one (hopper's `spec.design`). The project's `claude/hopper/redesign.md` has
why, and what's still to come (hopper-stack).

## Rules that must not be broken

1. **Going round changes nothing a hopper does.** Any way through the forms ends in the same JSON
   (`test_cli.ConvertingTests.test_every_way_round_ends_in_the_same_stack`).
2. **Nothing is left out quietly.** What a form has no room for is a note, or a comment at the end of a `.hop`.
3. **No secret's value leaves an env file.** hop can't tell which variables are secrets, so any that isn't one of
   hopper's settings (or `PUID`, `PGID`, `TZ`) is written by name. Only `Stack.to_json` fills any in. Tests
   put a word in the env files and look for it everywhere.
   A `.stack` never holds a value of an env file's. `Env` and `Stack` don't show theirs, not even in `repr`.
4. **A compose file is changed in place** (`yaml.write`): one setting changed is one value changed, and a stack nobody
   changed comes back byte for byte.
5. **hopper's rules are hopper's.** How a setting is read, what a folder's default is, what a processor is: all of it is
   asked of `hopper.spec`. Nothing else of hopper is imported, and nothing of hopper-yard (`test_boundaries.py`).
6. **The compiler never invents or repairs.** A line that can't work is a problem at that line. (What nobody said, it
   fills in: a hopper between two shares works in its output's, or it couldn't start.)
7. **hop never writes over a file** without `--force`, and never makes a compose file anew where there is one.
8. **What a hopper is, is hopper's.** `stack.Stack` holds a `Design` and an `Env` and has methods; it has no field for
   an input or a processor, or there are two models again (`test_boundaries`).

## Code map

```
hop/
  cli.py        the command, hop FROM [TO]: arguments, reading and writing files, what's said, the exit status
  formats.py    the forms: FORMATS, format_of (a file's name), looks_like (a text); read (anything -> Read), write (Read -> a
                form, onto the text of the file that's there), and what a form has no room for
  stack.py      Stack: a stack in hand, a .stack (hopper.spec.design's Design) and its env files; open, only, to_yaml ...
  env.py        Env: the env files around a stack, in their order (in_order: the last wins). all_values fills in ${NAMES},
                for_container is what a hopper is given, for_json that, fit to be written down; read_values
  yaml.py       a compose file read into a .stack and a .stack written into one, by one table (its docstring has it). read
                -> Found: the design, and what only the file says (services, shares, data folders, the web UI); wrong (hopper
                would refuse it) and unsayable (a .stack has no way to say it; the file is right). typed: a hopper's
                settings as text, from hopper-yard's form
  mounts.py     what a hopper mounts, from its folders; places (each folder, whole), share_of
  merge.py      what was changed in a .hop or a .json, taken to the stack a compose file has: there, was, now
  moves.py      Moves: what a person does to a stack on hopper-yard's board: add, connect, fan_out, point, join_folders ...
  rules.py      what's wrong with a stack, asked of its graph (hopper.spec.graph): a small function a rule, check asks
                them all. Problem, with its level
  drawing.py    mermaid: a stack's graph, walked
  variables.py  compose's ${NAMES}: parts, fill (values), names; read_env (an env file, as compose reads it); by_name and
                spelled (${X:-default} to a .stack's ${X}, its default kept apart, and back)
  blueprint.py  the names hop goes by: PROCESSORS/POSTPROCESSORS (organization_of), CONTAINER_VARIABLES, the images
  compose.py    a compose file through yaml-edit: name, services, environment, env files, volumes; set in place.
                Knows nothing of hoppers
  templates.py  the text of what's new in a compose file: the file, a hopper's service, the web UI's; Setup
  language/     the .hop compiler, in stages: tokens, parse, names, facts, design (each hopper from its facts: a .stack).
                checks (rules.py's questions, in the .hop's words and at its lines), preprocessor (^base's options),
                mistakes (error, problem, warning, note), printer (a .stack as .hop, with the names of the one that's there)
tests/          unittest; stacks/ holds the test stacks (helpers.py says which are what; hop/ has each example .hop
                beside the compose file it compiles to, compared byte for byte); by_hand/stacks.py, for the owner's own
```

## Working on it

```
cd tests && python3 -m unittest          # about 20 s
python3 -m pyflakes hop tests
python3 -m hop tests/stacks/hop/tv.hop   # from a clone (needs yaml-edit)
```

- With `docker compose` installed, what's written is checked with `docker compose config`
  (`helpers.compose_problem`).
- `tests/test_docs.py` compiles every ```` ```hop ```` block in the documentation and compares its tables with the
  code. A fragment that isn't a whole file is a ```` ```text ```` block.
- yaml-edit (pinned, 0.2.1) and networkx (hopper's graph stands on it) are the only dependencies besides hopper. hopper
  isn't listed in `pyproject.toml`, since PyPI has a stranger's package of that name.
- A new key of a hopper's item is a line in `yaml.py`'s table, and goes both ways. What a .stack can't say is `unsayable`, never
  dropped: then a `.stack` made of the file is refused, and the file can still be written into.
- hopper-yard's hop tab prints a stack, and writes the edit onto its file, on real stacks. With nothing edited
  the file must not change, and what hop has no words for is said in a comment (`test_merge`, `test_printer`). It holds
  because `merge` compares the .hop with what hop said of the file before: don't add a rule for each thing to keep.
- hopper-yard takes `yaml`, `moves`, `mounts`, `rules`, `env`, `formats`, `templates`, `blueprint`, `variables` and `language`: change a
  name there, and its import moves with it.
- A change to the language: `tokens` or `parse` or `names`, then `printer` (it has to print what compiles back to the
  same file), an example in `tests/stacks/hop`, `docs/language.md`, and hopper-yard's `web/src/pane/hopLanguage.js`
  (the board's colours).
- Taking up a newer hopper: check out its tag in `external/hopper`. A new setting comes by itself (`^base`'s
  options and the JSON are read from `hopper.spec.settings`); `test_docs` then asks for its row.
- Mermaid labels were checked with the real Mermaid 11 (npm) in a browser. `drawing.quoted` escapes what would end a
  label or be read as HTML or a list.

## Where things stand

Lifted out of hopper-yard 0.10.1 with its history (2026-12-21). hopper-yard has it as a submodule, `external/hop`,
since its 0.11.0.

`external/hopper` is at hopper's 0.19.0. hopper-yard checks that its own hopper is the same commit.

The redesign's steps 1 to 5 are done (December 2026). Step 6 is hopper-stack's.

Every form can be read but the diagram. A `.graph` says some things twice, so it's checked as it's read
(`graph.check`): an edit that isn't made in both places is refused, never dropped.

Not done: `overlapping_globs` (`language/checks.py`) uses `fnmatch`, which isn't hopper's rule (`rules.match`): it
misses `*.jpg` after `*.JPG`. Not a plain swap, since `a.nfo` after `/*.nfo` must stay quiet. A fan-in through an
unnamed folder (`#a | #movies` and `#b | #movies`) is an error, and the printer notes it; paths with spaces in a folder's
declaration; captures in globs (hop.md, "Hopper changes it suggested").

## Conventions

- Commit or push only when the owner asks. Work on a branch; open a PR into `main`. End commit messages with the
  attribution lines the session gives.
- Simple names a person would use, and code whose flow reads top to bottom; each part small enough to test on its
  own. Every module's docstring says what it's responsible for.
- Explain in plain terms. The owner knows Python and Unix well, testing less.
