# hop

**hop** writes stacks of [hoppers](https://github.com/yeroc03/hopper) and converts them
between forms. A hopper is a container that watches one folder, runs a program over what
arrives, and puts the results in another. A stack is several of them, joined by their folders.

A stack in the hop language says what it does and leaves out the machinery:

```hop
stack books
env   stack.env

$books   = /volume2/books
$input   = $books(_download)
$output  = $books(sorted)
$rejects = $books(_unsorted)

@convert = pdf_printer:v1.0

#split = (@move +cleanup)
#epubs = (@convert)
#pdfs  = (@move)

default 2> $rejects

$input > #split
#split *.pdf  | #pdfs  > $output
#split *.epub | #epubs > $output
```

`hop books.hop books.yaml` turns that into the compose file that runs it, about 60 lines, and
`hop books.hop -t mermaid` into this:

```mermaid
flowchart LR
  f1[("books/_download")]
  f2[("books/_unsorted")]
  f3[("books/sorted")]
  h1[\"split<br>move"/]
  h2[\"epubs<br>pdf_printer"/]
  h3[\"pdfs<br>move"/]
  f1 --> h1
  h1 -- "*.epub" --> h2
  h1 -- "*.pdf" --> h3
  h1 -.-> f2
  h2 --> f3
  h2 -.-> f2
  h3 --> f3
  h3 -.-> f2
```

- [The language](docs/language.md): how to write one
- [The forms](docs/formats.md): what each holds, and what's lost between them
- [The JSON](https://github.com/yeroc03/hopper/blob/main/docs/stack.md) is hopper's own form, and
  documented there

## Using it

```
hop movies.hop                      the stack, to the screen
hop movies.hop movies.yaml          compile it: a compose file to deploy
hop movies.yaml movies.hop          a compose file, as hop
hop movies.yaml movies.stack        the stack itself, its variables by their names
hop movies.stack movies.json        resolved, with the env file's values
hop movies.yaml -t mermaid          a diagram, to the screen, for a page of Markdown
hop movies.hop movies.yaml --force  into the compose file that's there: only what's different
```

| Form | File | Read | Written |
|---|---|---|---|
| `stack` | `.stack` | yes | yes |
| `hop` | `.hop` | yes | yes |
| `compose` | `.yaml` `.yml` | yes | yes |
| `json` | `.json` | yes | yes |
| `graph` | `.graph` | yes | yes |
| `mermaid` | `.mmd` `.mermaid` | | yes |

A file's name says which form it's in. Every form is read into [a `.stack`](docs/formats.md#the-stack-in-the-middle) and
written from one, so any that can be read can be written as any other. With one file, the stack goes to the screen, and
`-t` says as what. A file of `-` is standard input: `ssh nas cat stacks/tv.yaml | hop - -t hop`. `hop --help` has the rest.

- **It never writes over a file** unless you say `--force`, and it never rewrites a compose file. With `--force` it sets
  the values that differ, where they are. The comments, the layout and what's no part of a hopper stay.
- **What's wrong is said at its line**, as a compiler does: `books.hop:19:9: error: #pdfs is never
  declared`. With an error nothing is written. A **problem** (two hoppers watching one folder, say) is a
  stack that can be written but shouldn't be run. A **warning** is something to know.
- **It exits** with 0 when all is well, 1 when the stack was written but has problems, and 2 when nothing
  was written.
- **`${NAMES}` keep their names** everywhere but in a `.json`, which has the values from the env files beside the
  stack, or from `--env-file`. One that could be a secret stays a name there too.
- **The stack's web page** ([hopper-stack](https://github.com/yeroc03/hopper-stack)) goes into a compose file when you ask:
  `--web-ui`, or `--web-port 8381` for a port of its own.

hop converts. It doesn't deploy, commit or talk to Docker:
[hopper-yard](https://github.com/yeroc03/hopper-yard) does, with hop inside it.

## Installing it

It needs Python 3.13. With [uv](https://docs.astral.sh/uv/), which fetches that by itself if you
don't have it:

```
git clone --recurse-submodules https://github.com/yeroc03/hop && cd hop
uv tool install . --with ./external/hopper
```

Or with pip, in an environment of its own:

```
python3.13 -m venv ~/.local/share/hop
~/.local/share/hop/bin/pip install ./external/hopper .
ln -s ~/.local/share/hop/bin/hop ~/.local/bin/hop
```

hopper has to be the one in `external/hopper`. There's an unrelated package with that name on PyPI.

From a clone, without installing it: `pip install yaml-edit==0.2.1 networkx`, then `python3 -m hop`.

## Trying it on your own stacks

`tests/by_hand/stacks.py` takes a folder of compose files and checks each one: that writing it back changes nothing, that
one change is one value changed, and that it comes back the same through a `.stack` and a `.hop`. It changes no file and
reads no env file.

```
uv run --no-project --python 3.13 --with . --with ./external/hopper python tests/by_hand/stacks.py ~/stacks
```
