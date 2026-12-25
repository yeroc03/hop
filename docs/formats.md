# The forms a stack can be in

| Form | Is | Good for |
|---|---|---|
| **hop** | what the stack does ([the language](language.md)) | writing one |
| **compose** | what Docker runs | deploying it |
| **json** | hopper's own form ([field by field](https://github.com/yeroc03/hopper/blob/main/docs/stack.md)) | giving it to another program, or to a hopper |
| **stack** | the same JSON, [as it was designed](https://github.com/yeroc03/hopper/blob/main/docs/stack.md#a-stack-as-its-designed): its variables by their names, and only what was chosen | keeping it, changing it, moving it to another machine |
| **graph** | its hoppers and folders, and every line between them | looking at, or drawing or changing it with another program |
| **mermaid** | a diagram | a page of Markdown |

## The stack in the middle

Every form is read into a `.stack`, and written from one. So what a hopper is has one description, hopper's own, and what's
wrong with a stack, its `.graph` and its diagram are worked out once, whatever it came from.

In Python it's a `Stack`, a `.stack` and its env file together:

```python
from hop.stack import Stack

stack = Stack.open("movies.yaml")           # or a .hop, a .stack, a .json, a .graph
stack.save("movies.stack")
stack.to_json()                             # resolved, with the env file's values
stack.only("tv").to_json()                  # what that one hopper runs from
stack.to_yaml(), stack.to_hop(), stack.to_mermaid()
```

The env file's values are never printed or saved. `to_json` puts in the ones hopper has a place for, and what may
be a secret by its name.

## Writing into a compose file

The compose file is what's deployed, and often what's edited by hand, so hop doesn't make a new one over it.
`hop movies.stack movies.yaml --force` reads the file that's there, compares the two stacks, and sets the values that
differ, each where it is. A stack that's the same leaves the file as it was, byte for byte.

- **What a stack has no place for stays**: comments, the order and the layout, another service, a network.
- **A hopper's mounts follow its folders.** They're worked out, so an output in another share brings that share's mount,
  and takes out one that nothing uses.
- **A variable stays a variable**, in the file's own words: `${MOVIES:-/volume2/movies}`.
- **From a `.hop` or a `.json`, only what you changed is written.** Neither can say everything a compose file does (a
  memory limit, a workspace set by hand), so hop compares the new one with what the old file would have said in that form,
  and takes the difference, as git merges. An edit to a command that replaces something hop can't say is a warning.

A `.hop` that's there is taken care of too. Written over with `--force`, it stays as it is when it says the same
stack already. Otherwise it's printed again with the names it had, and its comments go.

## What never changes

Whichever way a stack goes round `hop`, `compose`, `stack` and `json`, it does the same thing: the same hoppers by
name, watching and filling the same folders, running the same code with the same arguments and settings, and
the same steps in the same order. The tests take every example all the way round.

## What's lost

Notes belong to the file they were written in, and names of folders and processors to the `.hop`. Beyond that:

| Going to | It has no room for | So |
|---|---|---|
| **stack** | a service that's no hopper, a network | there's a note |
| **hop** | that too; two hoppers filling a third's folder without naming it; a setting or a limit written with a `${VARIABLE}`; how a hopper's container is run, beyond the usual; `PUID`, `TZ`, `APPRISE_URLS` and the rest of what hopper reads from a stack's env file | they're listed at the end of the `.hop`; for the last there's a note |
| **json** | variables (the values are there instead); what an env file gives a hopper's processor | there's a note for the second |

A **note** goes to standard error. Nothing else is left out.

**A compose file can say a few things a `.stack` can't**: a variable that means one thing when it's set and another when
it isn't (`${X:+...}`), a default made of another variable, a token's value written straight in (it belongs in the env
file). hop says which, and makes no `.stack`, `.hop`, `.json` or `.graph` of it, since that would be another stack. The file
itself is right: it can be written into, and hopper-yard deploys it.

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
program in another language that wants to draw a stack, follow a file through it or change it. Some of the README's example:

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

**It holds the whole stack**, so `hop media.graph media.stack` gives the one it was made from, letter for letter.

**An edit has to be made everywhere it's said.** A `.graph` says some things twice: a splitter's rules say which files go
where, and so do its lines (`files`); a folder has its real path (`id`) and its path in the stack's words (`written`). When the two
disagree hop refuses the file and says where, rather than guess which of them you meant:

```text
hop: tv.graph: the folder /volume2/tv/_again is written as ${TV}/_retry, which is another
```

It needs no env file, but for a variable in a splitter's rules, whose value decides where they lead. Keys of another
program's own, a position to draw a box at, say, aren't read, and aren't there when hop writes the file again.

To change a stack by hand, the `.stack` is easier: it says each thing once.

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
