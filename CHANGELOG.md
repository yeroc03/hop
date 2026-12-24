# Changes

## Unreleased

- **A `.hop` compiles straight to a `.stack`** (hopper 0.16.0's form of a stack as it's designed): `hop movies.hop
  movies.stack`. Variables stay variables, and it says only what the `.hop` says. It needs no env file. `hop
  movies.stack movies.json` resolves one with the env file's values. A compose file can't be made of a `.stack` yet
  ([the forms](docs/formats.md#the-stack-in-the-middle)).
- `hop FROM TO` is enough: `hop movies.hop movies.yaml`. `-o` still works.
- `hop.stack.Stack`, for Python: a stack and its env file, with `open`, `only`, `to_stack`, `to_json` and `save`.
- The order hoppers are declared in never changes the stack. In a chain (`#a | #b | #c`), a hopper could set files
  aside in another folder than its feeder's, if they were declared in another order than they work in.
- What hopper would refuse is an error at the hopper's line: a processor called `fil*ebot`, a setting it hasn't got, a
  number that isn't one, two steps with one name. It was written, and the hopper didn't start.
- `${NAME}` in an argument is the variable, when the `.hop` declares `<NAME>`. It was text.
- JSON made of a `.hop` no longer says which image and data folder hop would have written in a compose file: a `.hop`
  doesn't say them.
- **What's wrong with a stack is asked of its graph** (`hop.rules`), for a `.hop`, a `.json` and now a `.stack` too. The
  messages are the ones there were. A hopper with no input is no longer said to leave what it feeds without files.
- **A pipeline can go from one share to another.** It was always a problem. Now it goes by the `--staging` of the
  hopper where it crosses: `reflink` is a problem, `reflink-or-copy` (the default) a warning, `copy` nothing. hop puts
  that hopper's workspace and unprocessed folder on its output's side, without which it wouldn't start. Two folders of
  one share, declared apart, are one share and one mount.
- **A `.graph`** in place of `.graph.json`: networkx's own form, with the hoppers whole and the files a splitter sends
  each way. A `.graph` and a diagram can be made of a `.stack`. A diagram also shows the folders nothing uses.
- hop needs [networkx](https://networkx.org) (3.4 or newer), for hopper's graph of a stack.
- hopper is taken up at 0.17.0.
- A hopper that splits files into others (`#split *.pdf | #pdfs`) with nothing feeding it is a problem, as any
  hopper without an input is. hop crashed.
- `env` takes a plain file's name. A glob crashed hop, and `{a}` or `"a #b"` wrote a compose file that named
  another file.
- A `$` in a folder's name is an error (`$$` is a dollar sign there, as in a compose file). compose would read a
  variable, so the hopper filled another folder, and nothing said so.
- **Applying a `.hop` to a compose file (hopper-yard's hop tab) changes only what was edited.** It's compared with
  what hop said of the file before, as git merges, so what hop has no words for stays. With nothing edited, no
  file changes. Before:
  - A `$` in an argument was doubled each time: `"$XDG_CACHE_HOME"` became `"$$XDG_CACHE_HOME"`, and the command
    was given the wrong text.
  - A compose variable in an argument (`${KEY}`) became its text. It stays, also when the rest of that command is
    edited.
  - A service called something else than its hopper was deleted, and written again without what hop doesn't know.
  - A workspace set by hand, an output in no share, a fan-in made on the board and a setting hop can't write went.
    `delete`, taken off by hand, came back. So did the Docker socket. A processor hopper can't read became `move`.
  - An edit to a command that replaces something hop can't say is a warning.
- **Printed as hop**, a stack has every rule into the same hopper (only the first was there), and quotes a word with
  a `{` or `[` that never closes, and an env file's name with a space, so they're read back. A folder in no share is
  named in a comment.
- A processor's folder with a space in its path is one word to hopper.
- A pipe that can't be made is cited at its own line, when the hopper has a `2|` too.
- `$NAME`, and a default inside a default, are filled in when a compose file's shares are checked. A folder written
  with one was said to be in no share.
- The compiler is easier to read, and otherwise does the same: writing the file is a stage with a file of its own,
  and the longest functions are several short ones.

## 0.3.0

- **A comment can follow code**: `// ` (two slashes and a space) and the rest of the line, anywhere but in
  parentheses. Before, only a whole line could be one. A path (`//nas/share`) and an address are read as they
  were. One that forgot its space (`//note`) is an error that says so.

## 0.2.0

On hopper 0.14.0.

- **`+clash`**, hopper's new step: a file whose name was taken goes in under another, free one.
- **`@move`'s rules and `+clash`'s are checked as hopper reads them.** A field it hasn't got (`{nmae}`) was
  compiled without a word, and the hopper then refused to start. Now it's an error at the line that wrote it.
- **`^base(--hash greedy)`**, from hopper 0.13.0.
- **The web UI is `hopper-stack`** in a new stack, from its own repository. A stack whose web UI is still
  `hopper-web` is read as before. Written from JSON, the web UI's image comes from the hoppers' registry, with
  its own tag: hopper-stack is versioned apart from hopper now.

## 0.1.0

hop's own repository. It was part of hopper-yard until now, as its compiler for `.hop` files and what
reads and writes a stack's compose file. That code came along with its history.

New here:

- **The `hop` command.** It reads a stack from a `.hop`, a compose file or JSON, and writes it as any of
  those, as a graph (JSON), or as a Mermaid diagram.
- **JSON**, in the form hopper defines (its `docs/stack.md`), both ways. Variables are filled in from the env
  files. Anything that could be a secret stays a name.
- **`@all`**, beside `@move` and `@none`: every file placed as it arrived.
- `@none(...)` with arguments is an error. It compiled, and hopper refused to start with it.
- [The language](docs/language.md) and [the forms](docs/formats.md), written down.
