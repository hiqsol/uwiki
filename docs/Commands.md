# Commands

```
uwiki build  <paths> [-o OUTPUT] [--title TITLE] [--html | --md] [--no-backlinks] [--no-front-matter] [--up URL] [--live]
uwiki watch  <paths> [build options] [-q]
uwiki serve  <paths> [watch options] [-p 8000] [--host 127.0.0.1] [--open]
uwiki check  <paths> [--orphans] [--unlisted] [--mentions] [--mentions-exclude GLOB] [--no-folder-links] [--max-lines N]
uwiki link   <paths> [--dry-run] [-w 70]
uwiki llms   <paths> [-o FILE] [--title TITLE] [--check]
uwiki index  <paths> [--check]
uwiki ls     <paths> [--external | --refs] [-z] [--only FILE...]
uwiki stats  <paths> [--by folder|KEY] [--top N] [--json]
uwiki wrap   <paths> [-w 70] [--check]
uwiki mv     <from> <to> [--dry-run]
uwiki site   build|watch [SITE] [-q] | init FOLDER [-- copier options]
uwiki lsp
```

`uwiki <command> --help` lists all options, [Config](Config.md) gives them defaults.
Paths are folders and files of a [vault](Concepts.md#vault).

## build

Writes `<name>.html` and `<name>.md`, named by `--title` or the folder, `-o out/Wiki.html` only one;
the wiki is titled as its index page is (`README.md`, `index.md`), unless `--title` is given;
a page shows its folders, metadata and front matter; a link to a page left out fails the build;
`--up ./` links the logo before the title, and the `u` key, to the index of a site of several wikis.
Build refuses to overwrite existing files unless they are recognized as uwiki output.
It marks generated Markdown so vault scans skip it and subsequent builds can replace it.
If the destination is an older unmarked export, move it aside or choose a new output path.
[HTML page](HTML-page.md) tells what the HTML does.

## watch and serve

`watch` builds again on change of a page, attachment or the config, told by filesystem events, idle otherwise,
in the folders the vault takes, symlinked ones too; `serve` also serves the HTML
on `http://127.0.0.1:8000`, reloading the page, its blocks with `data-line` of the source line they start at;
both restart on change of uwiki's own code, as on upgrade, unless it fails to import,
and of options the config gives them.
`watch --live` for a web server serving the output: the page asks the server for its `Last-Modified`
every 5 seconds while shown and reloads, keeping the scroll position and search, when the wiki was built again;
output files are replaced at once, never served half written.

## check

Reports unresolved links, headings, items and [refs](Concepts.md#refs), refs defined twice, missing images,
front matter out of `[schema]` and list numbering (a numbered list counts on by one from its first number)
as `path:line: message`, exits 1 if any:

- `--orphans` reports [orphans](Concepts.md#orphan)
- `--unlisted` and `--mentions` warn about pages their folder page does not link
  and plain text mentions of page titles, outside `index` blocks and pages `--mentions-exclude` matches
- `--max-lines` reports longer pages
- `--acyclic KEY` reports pages a chain of pages that front matter key names leads back to,
  `[check] inverse` page valued keys that do not name each other back
- `--stale-days N` warns about pages whose latest `--stale-date KEY` is older,
  `--stale-until KEY` about pages whose date in that key has come
- `[check.code-paths]` reports code spans ending in `.md` or holding a `/` in matching pages
  that name no file or folder in the folder it gives
- `[check] layers` makes a page link only to pages of its layer or earlier ones, see [Config](Config.md)

## link

Links the plain text mentions `check --mentions` warns about: `[[Star]]s`, the first one of each page
a page does not link yet, by name or path, every one with `--mentions-every`.
Code, links, bold definitions and italics are left alone: italics keep a title, `*Rules of Play*`,
or a capitalized word, `*Hidden* information`, unlinked.

## llms

Writes [llms.txt](https://llmstxt.org): a section per folder of `- [title](path): description`.

## index

Fills `<!-- generated: NAME -->` ... `<!-- /generated -->` blocks of pages
with the other pages of their folder, `- [title](path): description` each,
keeping their order and the lines linking subfolders, `--check` reports blocks out of date;
`[index.NAME]` of the [config](Config.md) changes lines, order and what is left out.

## ls

Lists the files commands take, `--external` external links, `--refs` the [refs](Concepts.md#refs) they define
as `ref<TAB>path:line<TAB>what it defines`, for other tools and agents:
`uwiki ls -z docs | xargs -0 typos`, `uwiki ls --external docs | lychee -`, `uwiki ls --refs . | grep ^doc:245`.
`--only FILE...` lists just those of the files given the paths list, as named, `-` reads them from stdin:
what a git hook or a lint runner hands over, judged by the vault of the paths and its excludes,
where named as paths each would be in the vault of its own folder: `uwiki ls -z . --only {{files}} | xargs -0 -r typos`.

## stats

Counts pages, words, lines, headings, items, links and images by folder or front matter key.

## wrap

Rewraps paragraphs and list items longer than `-w 70`, `--check` reports them.

## mv

Moves a page, folder or attachment rewriting every link to it, with `git mv` in a git work tree.

## site

A site is a folder whose `site.toml` lists vaults, for a web server to serve each at `/<name>`
and the index of them at `/`:

```toml
title = "wiki.example.com"   # of the index page
out = "pages"                # default, relative to the site folder

[build]                      # options of build for every vault, as on the command line
up = "./"                    # the logo leads to the index
live = true                  # open pages reload once rebuilt

[vaults]                     # name = "path", ~ and relative paths allowed; the name is the URL
notes = "~/notes"
docs = { path = "~/src/app/docs", title = "App", exclude = ["drafts"] }
```

- `site build` builds every vault into `<out>/<name>.html`, its `uwiki.toml` giving defaults,
  `[build]` and then the vault's own table overriding them, and writes `<out>/index.html`;
  a vault whose folder is missing is skipped with a warning and exit code 1
- removing a vault from the config retires its generated HTML from the same output directory on build or watch restart
- `site watch` writes the index, builds every vault, then each again on its change, in one process
  watching the folders of all, as `watch` does one; it restarts on change of uwiki and of `site.toml`,
  as a vault added or removed changes the index, unless `site.toml` fails to load
- the index lists the vaults with the time each was built, from the `Last-Modified` the web server gives
- `site init FOLDER` makes a site from the [copier](https://copier.readthedocs.io) template in `site/`:
  oauth2-proxy with Google login, a systemd unit running `site watch`, mise tasks;
  `copier update` in the site takes later versions

## lsp

Language server for editors, see [Editors](Editors.md).
