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
.hop ──compile──▶              ──▶ .stack, .json
.json ─────────▶   a .stack    ──▶ its graph ──▶ .graph, mermaid, what's wrong with it
.stack ────────▶      │
                      ▼
.yaml ─────────▶  a compose file    ──▶ .hop, .json
```

**A redesign is under way** (the project's `claude/hopper/redesign.md`: read it first). The `.stack` is to be what every
form is read into and written from. The `.hop` compiles to one (step 2); the rules, the `.graph` and mermaid are asked
of its graph (step 3). The compose file still goes the old way, by `model.py`, and moves in steps 4 and 5.

## Rules that must not be broken

1. **Going round changes nothing a hopper does.** Any way through `hop`, `compose` and `json` ends in the same
   JSON (`test_cli.ConvertingTests.test_every_way_round_ends_in_the_same_stack`).
2. **Nothing is left out quietly.** What a form has no room for is a note, or a comment at the end of a `.hop`.
3. **No secret's value leaves an env file.** hop can't tell which variables are secrets, so any that isn't one of
   hopper's settings (or `PUID`, `PGID`, `TZ`) is written by name: `variables.refer`, never `variables.fill`. Tests
   put a word in the env files and look for it everywhere.
   A `.stack` never holds a value of an env file's. `Env` and `Stack` don't show theirs, not even in `repr`.
4. **A compose file is changed in place** (`translate.write_stack`): one setting changed is one value changed, and a
   stack nobody changed comes back byte for byte.
5. **hopper's rules are hopper's.** `blueprint.py` reads settings through `hopper.spec`, with what compose needs
   around it. Nothing else of hopper is imported, and nothing of hopper-yard (`test_boundaries.py`).
6. **The compiler never invents or repairs.** A line that can't work is a problem at that line. (What nobody said, it
   fills in: a hopper between two shares works in its output's, or it couldn't start.)
7. **hop never writes over a file** without `--force`.
8. **What a hopper is, is hopper's.** `stack.Stack` holds a `Design` and an `Env` and has methods; it has no field for
   an input or a processor, or there are two models again (`test_boundaries`).

## Code map

```
hop/
  cli.py        the command: arguments, reading and writing files, what's said, the exit status
  formats.py    the forms: FORMATS, format_of (a file's name), looks_like (a text); read (anything -> Read: a
                compose file, its env files, what's wrong), write (Read -> a form, and what it has no room for)
  stack.py      Stack: a stack in hand, a .stack (hopper.spec.design's Design) and its env files; open, only, to_json ...
  env.py        Env: the env files around a stack, what they fill in and what they give a hopper, fit to be written down;
                read_values
  exchange.py   compose <-> hopper's JSON. from_compose: each hopper from its service, its env files filled
                in or named; to_compose: templates' new file, _shares worked out from the folders
  rules.py      what's wrong with a stack, asked of its graph (hopper.spec.graph): a small function a rule, check asks
                them all. Problem, with its level
  drawing.py    mermaid: a stack's graph, walked. of_compose: the graph of a compose file, until it's read into a .stack
  variables.py  compose's ${NAMES}: parts, fill (values), refer (names), names; read_env (an env file, as compose reads it);
                by_name and spelled (${X:-default} to a .stack's ${X}, its default kept apart, and back)
  blueprint.py  hopper's rules, through hopper.spec: settings as compose writes them, same_meaning,
                PROCESSORS/POSTPROCESSORS (in_organization, organization_of), CONTAINER_VARIABLES
  compose.py    a compose file through yaml-edit: name, services, environment, env files, volumes; set in place.
                Knows nothing of hoppers
  model.py      Stack, Hopper, Folder, Share, Mount: plain data, folders worked out from the hoppers
  translate.py  read_stack (text -> Stack), write_stack (Stack -> text, in place)
  templates.py  what's written new: a stack's file, a hopper's service; Setup
  checks.py     rules.py's questions as asked of a compose file (model.Stack): what hopper-yard's board uses. Goes in
                steps 4 and 5
  edits.py      actions on a stack: add_hopper, connect, fan_out, connect_aside ... (hopper-yard's board)
  language/     the .hop compiler, in stages: tokens, parse, names, facts, design (each hopper from its facts: a .stack).
                Then, until a compose file is made of a .stack too: build (the .stack as model.Stack), checks, write
                (a new file, or onto one that's there). preprocessor (^base's options), mistakes
                (error, problem, warning, note), printer (a stack as .hop)
tests/          unittest; stacks/ holds the test stacks (helpers.py says which are what; hop/ has each example .hop
                beside the compose file it compiles to, compared byte for byte)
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
- A rule that changes in `rules.py` changes in `checks.py` too while both are there. The one difference meant is the
  share rule: a compose file's hopper with folders in two shares is always a problem.
- hopper-yard's hop tab prints a stack, and compiles the edit back onto its file, on real stacks. With nothing edited
  the file must not change, and what hop has no words for is said in a comment (`PrintingTests`). It holds because
  `write_onto` compares the .hop with what hop said of the file before: don't add a rule for each thing to keep.
- hopper-yard takes `compile_hop`, `looks_like_hop`, `print_hop`, and `read_values` (`env.py` now) and `resolved_copy`
  (from `language/checks.py`): move one, and its import moves with it. It stays on the hop it's pinned to until step 5.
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

`external/hopper` is at hopper's 0.17.0 (44ae29a). hopper-yard checks that its own hopper is the same commit.

Not done: `overlapping_globs` (`language/checks.py`) uses `fnmatch`, which isn't hopper's rule (`rules.match`): it
misses `*.jpg` after `*.JPG`. Not a plain swap, since `a.nfo` after `/*.nfo` must stay quiet. A fan-in through an unnamed folder (`#a | #movies` and `#b | #movies`), which hop can't say and the printer
notes; paths with spaces in a folder's declaration; captures in globs (hop.md, "Hopper changes it suggested").

## Conventions

- Commit or push only when the owner asks. Work on a branch; open a PR into `main`. End commit messages with the
  attribution lines the session gives.
- Simple names a person would use, and code whose flow reads top to bottom; each part small enough to test on its
  own. Every module's docstring says what it's responsible for.
- Explain in plain terms. The owner knows Python and Unix well, testing less.
