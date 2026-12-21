# Backlog

Planned features in order of implementing, each with what makes it done.
Links resolve the same way in every command, new features reuse the vault resolver, not a copy of it.

## Page parsed once

A page is parsed once into a cached record: front matter items with their lines, malformed and unclosed
front matter, lines marked as code, headings with GitHub and uwiki anchors, numbered list items with
written and expected numbers, links with kind, position, line and parsed name, heading, item and text.
A link resolves through one `resolve_link` giving page, folder, attachment or none, heading and item found or not,
whether by alias and its anchor.
`check` reports from the record instead of a converter subclass, `Links` and `stats` count from it,
`mv` splices new link text at link positions, `wrap` and `ls` take code lines from it,
list numbering and item anchors share one list walker.
Done when no command but the renderer walks page text itself and the test suite passes unchanged.

## Attachments resolved once

Every reference to a local file resolves through one table of referenced attachments: `![[x.png]]`,
`[[x.pdf]]`, `![alt](../img/x.png)`, `[x](file.pdf)`, raw HTML `<img>`, `<video>`, `<audio>`, `<source>`
and `<iframe>` `src`. The table gives vault path, size, type and how many pages reference each file.
`build`, `check`, `serve` and `ls` take it, so a file resolves the same in every command.
Markdown syntax links and images to attachments are rewritten as wiki links are, not left relative
to the source page. Done when both syntaxes of a link and an embed to the same file render to the same URL.

## Attachment checks

`check` reports a missing file as such (`missing file: x.png`), not as an unresolved page link,
for both syntaxes and raw HTML; a reference leaving the vault (`../../public/x.png`) as a warning,
as a published build cannot serve it; a Git LFS pointer standing in for a referenced file.
`check --unused-files` reports attachments no page references; `check --max-file-size SIZE` warns about
referenced files over it. Done when each case has a test and the real vaults report what they hold.

## Media embeds

`![[clip.mp4]]` and other video renders `<video controls>`, `![[x.mp3]]` `<audio controls>`,
`![[doc.pdf]]` and `![[doc.pdf#page=3]]` an `<iframe>` showing the page, as Obsidian does.
Images get `loading="lazy"` and their intrinsic `width` and `height`, read from PNG, GIF, JPEG, WebP, BMP
and SVG headers, scaled by `|300`, so lazily laid out pages do not shift and anchors land where they should.
`#gh-dark-mode-only` and `#gh-light-mode-only` show an image in one color scheme only, as GitHub does.
Done when each type renders in a browser and a page with images keeps its scroll position.

## Attachment output

`build --attachments MODE` decides where referenced files go:

- `link`, the default: a path from the output to the file in the vault, as now
- `copy`: copies into a folder beside the HTML, `files/` for `index.html`, else `<name>_files/`,
  as browsers save a page complete; links point there, so any static server and `file://` serve it
- `embed`: images up to `--embed-max SIZE` go into the HTML as data URIs, each stored once in an asset table
  the page fills in, SVG URL-encoded rather than base64; other files are linked as with `link`

`--embed-max` also inlines small images in `copy`. A copy is skipped when size and mtime match,
copies of files no longer referenced are removed, files in the folder uwiki did not copy are kept,
it records what it copied in a manifest. Names keep their case and are URL-encoded.
Done when a copied build opened from `file://` and from a static server shows every image and download.

## Safe published files

SVG embedded as `data:` in `<img>` runs no scripts; an SVG copied for the same origin is sanitized:
scripts, event handlers, `javascript:` links and `foreignObject` removed.
`--strip-metadata` drops EXIF, XMP and IPTC from copied and embedded JPEG and text chunks from PNG,
keeping the orientation, so phone photos stay upright and publish no GPS position.
Done when tests show a script free SVG and a JPEG without location but with orientation.

## Site attachments

A site builds each vault into `<out>/<name>/index.html` with its files in `<out>/<name>/files/`,
copied as `--attachments copy` does. `/<name>` redirects to `/<name>/` as any static server does,
so the deployment template drops its rewrite rule; pages of the old layout `<out>/<name>.html` are retired.
A vault removed from `site.toml` takes its folder's generated files with it, other files stay.
`serve` serves only the files the build references.
Done when a site build and its deployment serve an embedded image and a linked download from each vault.

## Remote files downloaded

`build --download` fetches remote images, `![](https://...)` and `<img src="https://...">`, into a cache,
`~/.cache/uwiki/remote`, keyed by URL with its `ETag` and `Last-Modified`, asked again once a day,
so `watch` does not fetch on every build; offline it takes the cached copy and warns, without one
it keeps the remote URL. Downloaded files are attachments then: copied or embedded as their mode says.
`--download-max SIZE` caps a file. `check --remote` reports dead external links and images, opt-in
as it goes to the network. Done when a build with a local test server embeds and copies a remote image
and uses its cache when the server is gone.

## Files on a CDN

`build --files-url URL` points attachments at a CDN: copies are named by content hash,
`<hash>/<name>`, so each URL stays immutable and caches forever; uwiki writes them and the manifest,
a tool as `rclone` uploads the folder. A private site's attachments on a public CDN are public:
the docs say so. Done when a build with `--files-url` links every attachment at the URL and its hashed copy.

## Attachment stats and listing

`stats` counts referenced attachments and their bytes, `ls --attachments` lists them with how many
pages reference each, unreferenced ones too. Done when both report the fixture vault.

## Image processing

Large photos are shrunk, converted to WebP and given `srcset` widths on copy, as an option.
Needs an image library, Pillow, as an optional dependency. Done when a copied 4000px JPEG is served
as WebP widths with the original linked.

## Shared build options

Resolve build options once from typed values for CLI, vault config and site config.
Site build should pass options directly to the builder and avoid turning them into CLI arguments.
Done when each source of options validates the same types and a site can override a vault's true option with false.

## Browser smoke tests

Open a built fixture in a browser and exercise search, deep links and reload.
Run the smoke tests in CI before expanding the reader's interactions.

## HTML is a reading IDE

The one page HTML is a lightweight, fast IDE for humans reading a wiki that is the source others,
agents too, program in, commenting comes later. Everything below runs in the page, no build options.
