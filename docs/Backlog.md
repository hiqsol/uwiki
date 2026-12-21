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
