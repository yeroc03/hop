# Changes

## 0.7.0

- **`$movies = <MOVIES>` is enough** when the env file has `MOVIES`. It needed a line of its own, `<MOVIES>`, too.
- **`var <NAME>` declares a variable** ([variables](docs/language.md#variables-and-secrets)): `var <INBOX>`, or with a default,
  `var <MOVIES> = /volume2/movies`, where `var` can be left out. It takes the place of a `<NAME>` line, which said nothing by
  itself and is an error now that says what to write.
- **A variable with no value is an error** in a `.hop`, at the line that names it, and nothing is written. It was a warning, and
  the compose file couldn't be used. `PROCESSORS` and `POSTPROCESSORS` too, when a short name uses them. A `.stack` or a compose file
  is read as before.
- **A version goes after a colon in an address too**: `https://example.org/me/mine:v2`, as in `filebot:v1.0`. It was
  taken for the repository's name. `@v2` still works, and a `.hop` that hop prints has the colon.
- For Python: `formats.read` takes `more`, values that are about to be in the last env file.

## 0.6.0

- **A stack can have several env files**: `env common.env media.env`, or an `env` line for each. Every hopper reads them all, and
  so does the stack's web page. The last one wins, as in a compose file's `env_file:` ([where a value comes
  from](docs/language.md#where-a-value-comes-from)).
- With several env files (a compose file could have them already), which one's value filled in a folder was chance, and
  could be another each time hop ran. It's the last one's.
- A later env file can use what an earlier one says (`BOOKS=${SHARE}/books`), as in compose.
- A `.hop` made of a compose file with several env files has them on its `env` line. It had none, and nothing said so.
  Where hoppers read different ones, a comment at the end says which.
- For Python: `Env`'s methods say what they give. `from_folder`, `from_file`, `all_values`, `for_container` and `for_json` were
  `beside`, `of_file`, `all`, `gives` and `gives_a_hopper`. `fills` is gone. `env.in_order` is the order they're read in.

## 0.5.0

- **A `.graph` can be read** ([the graph](docs/formats.md#the-graph)): `hop media.graph media.stack`, or into a compose file.
  It was only written, though the whole stack was in it. So another program can change a stack and hand it back. Only the
  diagram can't be read now.
- A `.graph` that somebody edited is refused when it says two things at once (a splitter's line that none of its rules makes),
  with the line or the folder it's about.
- hopper is taken up at 0.19.0.

## 0.4.0

- **Every form is read into a `.stack`, and written from one** (hopper's form of a stack as it's designed, its variables by
  their names). So any form that can be read can be written as any other, a compose file and a `.hop` too, by one way
  ([the forms](docs/formats.md#the-stack-in-the-middle)).
- **The command is `hop FROM [TO]`.** `hop movies.hop` puts the `.stack` on the screen (it was JSON), and `-t` says as
  what instead. `hop movies.hop movies.yaml` writes a file, whose name says as what. `-o` and `-f` are gone: a file's name
  says what it is, and hop sees for itself what comes down a pipe (`-`).
- **`--force` on a compose file writes into it**: only the values that differ are set, and its comments and all else stay. It
  wrote a new file over it. A `.hop` that's there and says the same stays as it is; one that doesn't is printed again with
  its own names.
- **The stack's web page is no longer put in unasked.** `--web-ui` adds it, `--web-port N` on a port of its own.
- **A hopper's mounts are worked out from its folders** each time, and follow them.
- **Folders that nothing uses are kept**: `unattached_folders`, in a compose file under `x-hopper-yard`.
- `hop.stack.Stack`, for Python: a stack and its env file, with `open`, `save`, `only`, `to_yaml`, `to_hop`, `to_json` and the
  rest. `hop.yaml` reads and writes a compose file, and `hop.moves` changes a stack as hopper-yard's board does. They
  replace `model`, `translate`, `edits`, `checks` and `exchange`.
- **On the board, a pipe can join hoppers in two shares.** The one that takes works in its output's share, and the rule about
  shares says what that costs. A hopper's set-aside folder stays its own when it's fed by another.
- What a compose file can say and a `.stack` can't is an error when something else is made of it, which says what
  (a default made of another variable, a token's value written straight in).
- A setting of a hopper's own can hold a variable in a `.hop`: `FONTS=${MOVIES}/fonts`.
- `tests/by_hand/stacks.py` tries hop on a folder of your own compose files, and changes none of them.
- The order hoppers are declared in never changes the stack. In a chain (`#a | #b | #c`), a hopper could set files
  aside in another folder than its feeder's, if they were declared in another order than they work in.
- What hopper would refuse is an error at the hopper's line: a processor called `fil*ebot`, a setting it hasn't got, a
  number that isn't one, two steps with one name. It was written, and the hopper didn't start.
- `${NAME}` in an argument is the variable, when the `.hop` declares `<NAME>`. It was text.
- **What's wrong with a stack is asked of its graph** (`hop.rules`), for a `.hop`, a `.json` and now a `.stack` too. The
  messages are the ones there were. A hopper with no input is no longer said to leave what it feeds without files.
- **A pipeline can go from one share to another.** It was always a problem. Now it goes by the `--staging` of the
  hopper where it crosses: `reflink` is a problem, `reflink-or-copy` (the default) a warning, `copy` nothing. hop puts
  that hopper's workspace and unprocessed folder on its output's side, without which it wouldn't start. Two folders of
  one share, declared apart, are one share and one mount.
- **A `.graph`** in place of `.graph.json`: networkx's own form, with the hoppers whole and the files a splitter sends
  each way. A `.graph` and a diagram can be made of a `.stack`. A diagram also shows the folders nothing uses.
- hop needs [networkx](https://networkx.org) (3.4 or newer), for hopper's graph of a stack.
- hopper is taken up at 0.17.1.
- A hopper that splits files into others (`#split *.pdf | #pdfs`) with nothing feeding it is a problem, as any
  hopper without an input is. hop crashed.
- `env` takes a plain file's name. A glob crashed hop, and `{a}` or `"a #b"` wrote a compose file that named
  another file.
- A `$` in a folder's name is an error (`$$` is a dollar sign there, as in a compose file). compose would read a
  variable, so the hopper filled another folder, and nothing said so.
- **A `.hop` written into a compose file (as hopper-yard's hop tab does) changes only what was edited.** It's compared with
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
- `$NAME` is filled in when a compose file's shares are checked. A folder written with one was said to be in no share.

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
