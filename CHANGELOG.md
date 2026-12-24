# Changes

## Unreleased

- A hopper that splits files into others (`#split *.pdf | #pdfs`) with nothing feeding it is a problem, as any
  hopper without an input is. hop crashed.
- `env` takes a plain file's name. A glob crashed hop, and `{a}` or `"a #b"` wrote a compose file that named
  another file.
- A `$` in a folder's name is an error. compose would read a variable there, so the hopper filled another folder,
  and nothing said so.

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
