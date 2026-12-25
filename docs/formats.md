# The forms a stack can be in

| Form | Is | Good for |
|---|---|---|
| **hop** | what the stack does ([the language](language.md)) | writing one |
| **compose** | what Docker runs | deploying it |
| **json** | hopper's own form ([field by field](https://github.com/yeroc03/hopper/blob/main/docs/stack.md)) | giving it to another program, or to a hopper |
| **stack** | the same JSON, [as it was designed](https://github.com/yeroc03/hopper/blob/main/docs/stack.md#a-stack-as-its-designed): its variables by their names, and only what was chosen | keeping it, changing it, moving it to another machine |
| **graph** | its hoppers and folders, and every line between them | looking at, or drawing it with another program |
| **mermaid** | a diagram | a page of Markdown |

## The stack in the middle

A `.stack` is to be what every form is read into, and written from. A `.hop` is compiled straight to one, and a
`.json` is one already. What's wrong with them, their `.graph` and their diagram are worked out from it. A compose file
still goes its own way, as all of it did, so for now:

| | |
|---|---|
| `hop movies.hop movies.stack` | yes |
| `hop movies.json movies.stack` | yes |
| `hop movies.stack movies.json` | yes: resolved, with the env file's values |
| `hop movies.yaml movies.stack` | not yet |
| `hop movies.stack movies.graph`, or a diagram | yes |
| a `.stack` to a `.yaml` or a `.hop` | not yet |

In Python it's a `Stack`, a `.stack` and its env file together:

```python
from hop.stack import Stack

stack = Stack.open("movies.stack")          # or a .hop, or a .json
stack.save("copy.stack")
stack.to_json()                             # resolved
stack.only("tv").to_json()                  # what that one hopper runs from
```

The env file's values are never printed or saved. `to_json` puts in the ones hopper has a place for, and what may
be a secret by its name.

## What never changes

Whichever way a stack goes round `hop`, `compose`, `stack` and `json`, it does the same thing: the same hoppers by
name, watching and filling the same folders, running the same code with the same arguments and settings, and
the same steps in the same order. The tests take every example all the way round.

## What's lost

Notes and names belong to the file they were written in. Beyond that:

| Going to | It has no room for | So |
|---|---|---|
| **hop** | a setting written with a `${VARIABLE}`; `PUID`, `TZ`, `APPRISE_URLS` and the rest of what hopper reads from a stack's env file; two hoppers filling a third's folder without naming it | the first and last are listed at the end of the `.hop`; for the second there's a note |
| **json**, from a `.hop` or a `.stack` | variables (the values are there instead); what an env file gives a hopper's processor | there's a note for the second |
| **json**, from compose | variables; what an env file gives a hopper's processor; mounts other than the share; a data folder that isn't `<root>/<stack>/<hopper>/data` | there's a note for all but the first |
| **compose**, from json | which share a folder is in | on a Synology it's `/volume2/movies`; anywhere else, the folder that holds all of the hopper's |

A **note** goes to standard error. Nothing else is left out.

## Secrets

JSON gets passed around, so no secret's value goes into it. hop can't tell which variables are secrets,
so it treats every one as if it were, except hopper's own settings and `PUID`, `PGID` and `TZ`:

```yaml
APPRISE_URLS: gotify://gotify.home.lan/${GOTIFY_TOKEN:?set it}      # in the compose file
```

```json
"APPRISE_URLS": "gotify://gotify.home.lan/${GOTIFY_TOKEN}"
```

Two things to keep in mind:

- **a value written straight into a compose file** is copied like any other. It was never a secret there;
- **a variable in a processor's or a step's arguments** is filled in, since that's part of what the hopper
  does. Arguments are no place for a secret: hopper shows them in its web page and its logs.

## The graph

A `.graph` is the stack with every line between its hoppers and folders worked out: which hopper watches a
folder, which ones fill it, and which files a splitter sends which way. It's for a person to look at, and for a
program in another language that wants to draw a stack or follow a file through it. Some of the README's example:

```json
{
  "directed": true,
  "multigraph": true,
  "graph": {
    "stack": "books",
    "variables": {"PROCESSORS": null},
    "hoppers": [
      {"name": "pdfs", "process": {"kind": "standard", "name": "move"}, "postprocess": [{"kind": "standard", "name": "delete"}], "docker": {"env_file": "stack.env"}}
    ]
  },
  "nodes": [
    {"id": "#pdfs", "kind": "hopper"},
    {"id": "/volume2/books/sorted", "kind": "folder", "written": "/volume2/books/sorted"}
  ],
  "edges": [
    {"source": "#split", "target": "/volume2/books/.hopperstack/books/pdfs", "exit": "output", "files": ["*.pdf"], "key": 0},
    {"source": "/volume2/books/.hopperstack/books/pdfs", "target": "#pdfs", "key": 0},
    {"source": "#pdfs", "target": "/volume2/books/sorted", "exit": "output", "key": 0}
  ]
}
```

It's hopper's form, [described in its spec](https://github.com/yeroc03/hopper/blob/main/docs/spec.md#a-graphs-file),
and [networkx](https://networkx.org)'s own, so `networkx.node_link_graph` reads it. The hoppers are the `.stack`'s,
without their folders: those are the lines. The folders have the values the env file gives them, as in a `.json`;
everything else stays by name.

It's only written. The `.stack` it's made from says the same in fewer words.

## What's wrong with a stack

hop asks the graph what's wrong with a stack, whatever it was read from:

- a hopper has no input, or two hoppers watch one folder, or one watches a folder inside another's;
- files can go round in a circle;
- a hopper waits for files that nothing sends it, or a splitter sends some where nobody takes them;
- a folder is among another stack's, or among the hoppers' workspaces;
- a pipeline leaves its share.

**Shares.** Two hoppers that are joined have a folder in common, so a pipeline only changes share inside a hopper: one
that takes its files in `/volume2/downloads`, say, and puts them in `/volume2/movies`. A reflink can't go from one share
to another, so what's said goes by that hopper's `--staging`:

| `--staging` | |
|---|---|
| `reflink` | a problem: it can't work |
| `reflink-or-copy`, as it is by default | a warning: each file may be copied in full |
| `copy` | nothing: you know |

On a Synology a share is `/volume2/movies`. Anywhere else a path can't say where a disk is mounted, so hop takes the
first folder (`/srv`), and `hopper check` finds the rest on the machine itself.

A compose file still goes by the older rule, that a hopper's folders in two shares are always a problem. That changes
when a compose file is read into a `.stack`.
