# Changes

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
