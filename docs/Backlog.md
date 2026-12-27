# Backlog

Planned features in order of implementing, each with what makes it done.
Links resolve the same way in every command, new features reuse the vault resolver, not a copy of it.

## Links rewritten and counted from one record

The converter notes every link of a page with where it leads, `scanner.links` keeps them for `check`, backlinks,
the language server and reading order. `mv` still walks the text by itself to splice new link text,
and `stats` counts links by patterns of its own, so some links count differently than they resolve.
Done when both take links from the record, kept with their place in the line, and `stats` says what changed in its counts.

## Image processing

Large photos are shrunk, converted to WebP and given `srcset` widths on copy, as an option.
Needs an image library, Pillow, as an optional dependency. Done when a copied 4000px JPEG is served
as WebP widths with the original linked.

## HTML is a reading IDE

The one page HTML is a lightweight, fast IDE for humans reading a wiki that is the source others,
agents too, program in, commenting comes later. Everything below runs in the page, no build options.
