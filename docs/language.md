# The hop language

A `.hop` file is one stack: what its hoppers are, and how files flow between them. It leaves out
everything that can be worked out: containers, mounts, the folders between two hoppers.

- [A first one](#a-first-one)
- [The signs](#the-signs)
- [Binding, and putting together](#binding-and-putting-together)
- [Processors and steps](#processors-and-steps)
- [Folders](#folders)
- [The preprocessor](#the-preprocessor)
- [The graph](#the-graph)
- [Sorting and splitting](#sorting-and-splitting)
- [Defaults](#defaults)
- [Variables and secrets](#variables-and-secrets)
- [Where a value comes from](#where-a-value-comes-from)
- [What you never write](#what-you-never-write)
- [When something's wrong](#when-somethings-wrong)

## A first one

```hop
stack letters
env   stack.env

// what runs
@envelope = envelope:v1.0

// where
$documents = /volume2/documents
$letters   = $documents(letters)
$mailed    = $documents(mailed)

// a hopper: a processor, and the steps after it
#envelope = (@envelope +delete)

// how files flow
$letters > #envelope > $mailed
```

It reads: a stack called `letters`. Its one hopper, `#envelope`, watches `letters`, runs the
`envelope` processor over what arrives, puts the results in `mailed` and deletes the originals.

A file has three parts, and this order reads best, though only the first line has a fixed place:

1. **the header**: `stack` and the stack's name, first of all. Then `env` and the env file its
   containers read, if it isn't `stack.env`; [it can be several](#where-a-value-comes-from). (`name` and `environment` are the same two words.)
2. **the declarations**: `something = what it is`, in any order.
3. **the graph**: arrows between names.

A comment is `//` and a space, on a line of its own or after something. The rest of the line is ignored:

```text
$letters > #envelope > $mailed      // the originals go, once they're in mailed
```

The space is what makes it one, so a path (`//nas/share`) or an address (`https://...`) is safe. In parentheses
`//` is never a comment: what's in there belongs to the processor, and jq, for one, has a `//` of its own.

Statements end with the line, or with `;`.

## The signs

The first character says what a word is:

| | Is | For instance |
|---|---|---|
| `#name` | a hopper | `#movies` |
| `$name` | a folder | `$download` |
| `@name` | a processor: the program a hopper runs | `@filebot` |
| `+name` | a step: what's done after it | `+delete` |
| `^name` | a preprocessor: how a hopper takes work in | `^patient` |
| `<NAME>` | a variable of the stack's | `<MOVIES>` |
| `{field}` | something `move` fills in | `{parent}/{name}` |

`#movies` and `$movies` are two different things. A word without a sign is an argument, a glob or a
keyword. One with a space, or any of `( ) > | , ;` in it, goes in quotes: `"{ny} {vf}"`.

## Binding, and putting together

Parentheses do two things.

**`name(arguments)` binds**: the same thing with something settled.

```text
@filebot_tv = @filebot(TheTVDB "{n}/{n} - {s00e00} - {t}")     // a processor and its arguments
+junk       = +cleanup(*.nfo *.txt)                            // a step and its
$download   = $movies(_download)                               // a folder inside a folder
^patient    = ^base(--quiet 10m)                               // the preprocessor and its settings
```

A binding can be bound again, and the arguments add up: `@filebot_tv(--lang de)`.

**`(parts)` puts a hopper together**, from things of different kinds:

```text
#tv = (^patient @filebot_tv +junk +notify FILEBOT_CPUS=2)
```

In this order: at most one `^`, exactly one `@`, any number of `+` in the order they run, and settings
as `NAME=value`. An argument is the processor's and goes inside its parentheses; a setting is the
hopper's and goes outside.

A hopper's name is who it is: its history and its data are kept under it. So hoppers don't bind.

## Processors and steps

| Declared as | Is |
|---|---|
| `@filebot = filebot:v1.0` | the repository `filebot` of your processors' organization, at the tag `v1.0` |
| `@filebot = filebot` | the same, at whatever its default branch holds. It works, with a warning |
| `@mine = https://example.org/me/mine:v2` | any repository, by its address, at a tag |
| `@mine = /volume1/dev/mine` | a folder on the NAS |

Steps are declared the same way: `+print = print:v1`. The organizations are two variables, `PROCESSORS`
and `POSTPROCESSORS`, whose values are in the env file. A short name needs its organization's; an address or a folder doesn't.

A version goes after a colon everywhere. (hopper's own way, `mine.git@v2`, works in an address too.)

hopper's own are there already:

| | Does |
|---|---|
| `@move` | places files where its rules say, or as they arrived |
| `@all` | places every file as it arrived |
| `@none` | places nothing: every file is set aside |
| `+delete` | deletes the originals |
| `+cleanup` | deletes leftovers nobody wants |
| `+clash` | places a file whose name was taken under another, free one: `Film (1).mkv` |
| `+notify` | sends a message |

[hopper's documentation](https://github.com/yeroc03/hopper/blob/main/docs/builtins.md) has them in full.

`+clash` takes rules like `@move`'s, matched on the name the file wanted, with a field for the number:

```text
+alternates = +clash(*.mkv "{parent}/{stem}{num: - alt%d}{suffix}")
```

hop checks `@move`'s rules and `+clash`'s as hopper will. A field it hasn't got, `{nmae}`, is an error at
the line that wrote it.

## Folders

A folder is a path, or a folder inside another:

```text
$movies   = /volume2/movies              // a share
$download = $movies(_download)           // /volume2/movies/_download
$library  = <LIBRARY>                    // a variable's value
```

Start from the share, and put the rest inside it: that's how hop knows which share a folder is in. Files move
between a hopper's folders by being renamed, and a rename stays inside one share.

A hopper can take its files in one share and put them in another. It then works in its output's: hop puts its
workspace there, and its unprocessed folder if you don't say where. The files have to get across first, so there's a
warning that they may be copied in full, unless `^base(--staging copy)` says you know
([more](formats.md#whats-wrong-with-a-stack)).

A folder can say how files are laid out in it, in `move`'s fields. Then only `@move` can fill it:

```text
$photos = $pictures(library/{mtime:%Y/%m}/{name})
```

## The preprocessor

`^` is how a hopper takes work in: when files are ready, and how many make a job. There's one, `^base`,
and you set what you want different:

```hop
stack music
$music = /volume2/music
$in    = $music(_download)
$out   = $music(sorted)

// an album arrives track by track: wait until it's whole
^patient = ^base(--quiet 10m --stalled 2h)

#music = (^patient @move)
$in > #music > $out
```

| | Sets | Is |
|---|---|---|
| `--quiet 10m` | `HOPPER_QUIET_SECONDS` | how long the folder has to be still before a job starts |
| `--stalled 2h` | `HOPPER_STALLED_MINUTES` | when an unfinished file stops holding up the rest |
| `--scan 10s` | `HOPPER_SCAN_SECONDS` | how often the folder is looked at |
| `--max-files 25` | `HOPPER_MAX_FILES` | the most files in a job |
| `--staging copy` | `HOPPER_STAGING` | how a job gets its copies: `reflink`, `reflink-or-copy`, `copy` |
| `--first-scan all` | `HOPPER_FIRST_SCAN` | what's there the first time: `now` counts it as seen, `all` as new |
| `--temp-patterns "*.part"` | `HOPPER_TEMP_PATTERNS` | names of files still being written |
| `--hash greedy` | `HOPPER_HASH` | when files are hashed: `greedy` as they arrive, `lazy` when they're read anyway, `none` |

A time always has its unit: `90s`, `10m`, `2h`.

## The graph

| | Means |
|---|---|
| `$in > #a` | `#a` watches `$in` |
| `#a > $out` | what `#a` finishes goes to `$out` |
| `#a 2> $aside` | what it couldn't place goes to `$aside` |
| `#a \| #b` | what `#a` finishes is `#b`'s to take |
| `#a 2\| #b` | what `#a` couldn't place is `#b`'s to try |

As in a shell, `1>` is `>` and `1|` is `|`. A line can hold a whole pipeline:

```text
$in > #tv > $sorted 2| #anime > $sorted 2> $unsorted
```

- **The lines are facts, in any order.** They're put together by name, so a hopper's input, output and
  leftovers can be on one line or on three.
- **`>` with no folder to go to** is left out: a hopper's output is then `processed` and its leftovers
  `_unprocessed`, beside the folder it watches.
- **`|` or a folder?** Use `|` for a hand-over you'll never look at, and a folder for one you want to
  browse. `|` also makes the taker delete what it takes, since nobody else would. With a folder of
  your own between them, say `+delete` yourself.
- **Several hoppers can fill one folder.** Name it: `#a > $staged`, `#b > $staged`, `$staged > #c`.
- **No two hoppers watch one folder.** To give files to two of them, split.
- **A folder that no line uses** is kept with the stack, and does nothing. hopper-yard's board shows it, to be joined later.
- **Several hoppers on one line**, for what they share: `#a, #b 2> $unsorted`.

## Sorting and splitting

`@move` takes globs, in front of the arrow. The first line that names a file takes it, and one
that no line names is set aside.

**Splitting** gives each kind of file to a hopper of its own:

```text
#split *.pdf          | #pdfs  > $output
#split *.epub *.mobi  | #epubs > $output
```

**Sorting** puts each kind in a folder of its own, which has to be inside the hopper's output:

```hop
stack inbox
$inbox  = /volume2/inbox
$in     = $inbox(_download)
$sorted = $inbox(sorted)
$images = $sorted(images/{mtime:%Y/%m}/{name})
$text   = $sorted(text)

#sort = (@move)

$in > #sort > $sorted
#sort *.jpg *.heic > $images
#sort *.txt *.md   > $text
```

Without fields, a folder keeps the layout the files arrived in.

## Defaults

`default` gives every hopper what it doesn't say itself. It can hold a preprocessor, an output and a
folder for leftovers:

```text
default ^patient > $sorted 2> $unsorted
```

## Variables and secrets

A variable is for what differs from one place to another. Its value is in the env file, and using it is enough:

```text
$movies = <MOVIES>
```

With no value anywhere it's an error, and nothing is written. (Read from a pipe, there's no folder to find an env file in, so hop
can't tell.)

`var` declares one, with a default or without:

```text
var <MOVIES> = /volume2/movies        // what it is, unless the env file says otherwise
var <INBOX>                           // the env file has to say
```

Before an `=`, `var` can be left out: `<MOVIES> = /volume2/movies`. Everything else in a `.hop` is declared by saying what it
is. A variable is the one thing that can be defined somewhere else, in the env file, which is why it has a word.

A list of them at the top says what the stack needs from outside, with room for why. Only a name that nothing but an argument uses has
to be in it.

**A secret is only ever in the env file**: hoppers get everything in it, so a `.hop` needn't mention one. `var <FILEBOT_LICENSE>`
says it has to be there.

In an argument, or in a setting of the hopper's own (`FONTS=${MOVIES}/fonts`), a declared name is written as `${MOVIES}`:
`@tool(--fonts ${MOVIES}/fonts)`. Any other `$` there is text, so a shell command keeps its own.

## Where a value comes from

| Written in | Seen by |
|---|---|
| an env file on the `env` line (`stack.env` when there's none) | every hopper in the stack, and what it runs |
| `NAME=value` in a hopper's parentheses | that hopper, and what it runs |

**The nearest one wins**: a hopper's own is over the env file's. A default in the `.hop`, `<MOVIES> = /volume2/movies`, is
for when no env file says.

A stack can have several env files, on one line or on several:

```text
env common.env media.env        // or: env common.env
                                //     env media.env
```

Every hopper reads them all, and **the last one wins**, so what many stacks share goes first (`PUID`, `TZ`) and what's this
one's own goes after it. Their order is the one thing here that counts: other declarations can be moved about.

Docker Compose has a file of its own, `.env`, for every stack in its folder. It fills in `<NAMES>` when no other env file does,
but the hoppers don't get what's in it, unless it's on the `env` line: `env .env stack.env`.

Run by hand, `docker compose` wants the same files in the same order: `--env-file common.env --env-file media.env`.

What's inside `@filebot(...)` is none of these: it's an argument, and only that program gets it.

## What you never write

hop works these out: the folders between hoppers joined by `|` (`.hopperstack/<stack>/<hopper>` in the
share), mounts, data folders and container names. The stack's web page isn't part of the stack: ask for it when you
compile (`hop tv.hop tv.yaml --web-ui`). hopper-yard always puts it in.

## When something's wrong

| | Is | Then |
|---|---|---|
| **error** | it can't be read: a name nobody declared, a variable with no value, a parenthesis never closed | nothing is written |
| **problem** | it reads, but it won't work: two hoppers watching one folder | it's written, and hopper-yard won't deploy it |
| **warning** | probably not what you meant: a glob that an earlier one always beats | |
| **note** | worth knowing | |
