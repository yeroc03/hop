# The forms a stack can be in

| Form | Is | Good for |
|---|---|---|
| **hop** | what the stack does ([the language](language.md)) | writing one |
| **compose** | what Docker runs | deploying it. It holds the most, and everything else is made from it |
| **json** | hopper's own form ([field by field](https://github.com/yeroc03/hopper/blob/main/docs/stack.md)) | giving it to another program, or to a hopper |
| **graph** | how the hoppers join, as JSON | drawing it, or asking questions about it |
| **mermaid** | a diagram | a page of Markdown |

## What never changes

Whichever way a stack goes round `hop`, `compose` and `json`, it does the same thing: the same hoppers by
name, watching and filling the same folders, running the same code with the same arguments and settings, and
the same steps in the same order. The tests take every example all the way round.

## What's lost

Notes and names belong to the file they were written in. Beyond that:

| Going to | It has no room for | So |
|---|---|---|
| **hop** | a setting written with a `${VARIABLE}`; `PUID`, `TZ`, `APPRISE_URLS` and the rest of what hopper reads from a stack's env file; two hoppers filling a third's folder without naming it | the first and last are listed at the end of the `.hop`; for the second there's a note |
| **json** | variables (the values are there instead); what an env file gives a hopper's processor; mounts other than the share; a data folder that isn't `<root>/<stack>/<hopper>/data` | there's a note for all but the first |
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

```json
{
  "graph": 1,
  "stack": "books",
  "hoppers": [
    {
      "name": "split",
      "runs": "move",
      "input": "/volume2/books/_download",
      "output": "/volume2/books/.hopperstack/books",
      "unprocessed": "/volume2/books/_unsorted"
    }
  ],
  "links": [
    {
      "from": "split",
      "to": "pdfs",
      "kind": "output",
      "folder": "/volume2/books/.hopperstack/books/pdfs",
      "files": ["*.pdf"]
    }
  ],
  "folders": [
    {
      "path": "/volume2/books/_download",
      "watched_by": ["split"],
      "filled_by": [],
      "set_aside_by": []
    }
  ]
}
```

| | Is |
|---|---|
| `graph` | `1`, this form's version |
| `hoppers` | each one, what it runs in a word, and its three folders |
| `links` | which hopper feeds which: `kind` is `output`, or `unprocessed` for what one couldn't place and the other tries. `folder` is the one between them. `files`, for a splitter, is the globs it sends that way |
| `folders` | every folder they use, and which hoppers watch it, fill it, and set files aside in it |

Nobody writes the links down. They're worked out from the folders, by
[hopper's rules](https://github.com/yeroc03/hopper/blob/main/docs/stack.md#how-they-join). So a graph can be
made of a stack, and never the other way.
