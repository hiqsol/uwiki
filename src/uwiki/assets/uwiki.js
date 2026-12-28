(function () {
  "use strict";

  var WORD = /[\p{L}\p{N}]+/gu;
  var WORD_SPLIT = /([\p{L}\p{N}]+)/u;
  var MAX_HITS = 30;  // sections listed under a page in the sidebar
  var URL_KEY = "q";

  var content = document.querySelector(".content");
  var sidebar = document.getElementById("sidebar");
  var lists = document.getElementById("_lists");
  var toc = document.getElementById("toc");
  var query = document.getElementById("query");
  var stats = document.getElementById("stats");
  var facets = document.getElementById("facets");
  var filters = document.getElementById("_filters");
  var fold = document.getElementById("fold");
  var counts = document.getElementById("counts");
  var problems = document.getElementById("problems");
  var pages = Array.prototype.slice.call(document.querySelectorAll(".content .page"));
  var data = readData();
  var active;  // TOC entry of the page being read, null for the root page or none, undefined till spy finds it
  var sections = null;  // search index, built on first search
  var vocab = new Map();
  var termCache = new Map();
  var nodes = [];  // page headers in order as a tree with their elements and state
  var built = [];  // nodes of pages, folders without one left out
  var nodeOf = new Map();  // page header: node
  var refs = null;  // page header: links to it and backlink titles naming it, read on first filtering
  var shownPages = pages;  // page headers in the page
  var marks = [];  // current search marks in content
  var markAt = -1;


  var HEADINGS = "h1, h2, h3, h4, h5, h6";

  function el(tag, className, text) {
    var res = document.createElement(tag);
    if (className) res.className = className;
    if (text !== undefined) res.textContent = text;
    return res;
  }

  function linkTo(id, className, text) {
    var a = el("a", className, text);
    a.href = "#" + id;
    return a;
  }

  // id an in-page link leads to, "" for a malformed one
  function hashId(href) {
    try {
      return decodeURIComponent(href.slice(href.indexOf("#") + 1));
    } catch (e) {
      return "";
    }
  }

  function targetOf(a) {
    return document.getElementById(hashId(a.getAttribute("href")));
  }

  // remembered per browser; a browser may deny storage
  function recall(key) {
    try {
      return localStorage.getItem(key);
    } catch (e) {
      return null;
    }
  }

  // null forgets it
  function remember(key, value) {
    try {
      if (value === null) localStorage.removeItem(key);
      else localStorage.setItem(key, value);
    } catch (e) {}
  }

  // images embedded in the HTML are kept once each by id, embeds name theirs in data-asset
  function fillAssets() {
    var assets = readJson("assets");
    if (!assets) return;
    document.querySelectorAll("img[data-asset]").forEach(function (img) {
      var src = assets[img.getAttribute("data-asset")];
      if (src) img.setAttribute("src", src);
    });
  }

  function readData() {
    return readJson("data") || { facets: [], pages: {}, backlinks: {}, backrefs: {} };
  }

  function readJson(id) {
    var script = document.getElementById(id);
    return script && parseJson(script.textContent);
  }

  function parseJson(text) {
    try {
      return JSON.parse(text);
    } catch (e) {
      return null;
    }
  }

  var READ_WPM = 230;  // words read a minute, for reading time

  // metadata and front matter blocks built from the data go before crumb and title, floating right one over
  // the other; metadata takes in what check reports, built into the header; their tables are built
  // when first unfolded, here or in a preview copying them, so opening the page builds folded lines only
  var issuesOf = new Map();  // page id: what check reports, taken out of its header

  function floatAsides() {
    pages.forEach(function (h) {
      var info = data.pages[h.id], problems = h.querySelector(":scope > details.problems");
      var issues = problems ? problems.querySelector(":scope > div") : null;
      if (issues && issues.children.length) issuesOf.set(h.id, issues);
      var blocks = [metadataBlock(h.id, info, data.backlinks[h.id] || [], backrefsOf(h.id), issues)];
      if (problems) problems.remove();
      if (info && data.frontMatter !== false) blocks.push(frontMatterBlock(h.id, info));
      blocks.filter(Boolean).reverse().forEach(function (block) { h.insertBefore(block, h.firstChild); });
    });
    document.addEventListener("toggle", function (e) {
      var block = e.target;
      if (!block.open || !block.dataset || !("page" in block.dataset) || block.querySelector(":scope > table")) return;
      var id = block.dataset.page, table = block.classList.contains("metadata")
        ? metadataTable(id, data.pages[id], data.backlinks[id] || [], backrefsOf(id), issuesOf.get(id))
        : frontTable(frontItems(data.pages[id]));
      block.appendChild(table);
      if (content.contains(block)) addRefs(table);
    }, true);
  }

  function backrefsOf(id) {
    return (data.backrefs || {})[id] || [];
  }

  // metadata as folded line of problems, tokens, backlinks, backrefs and file name unfolding into a table of
  // problems with links to where they are, stats, links to linking pages and to pages with refs defined here,
  // file name and folder; file name and folder only where title and crumb don't tell them, problems,
  // backlinks and backrefs only if any
  function metadataBlock(id, info, links, refLinks, issues) {
    var line = [], b = null;
    if (issues) b = el("b", issuesKind(issues), plural(issues.children.length, issuesKind(issues)));
    if (info) line.push(short(info.tokens || 0) + " tokens");
    if (links.length) line.push(plural(links.length, "backlink"));
    if (refLinks.length) line.push(plural(refLinks.length, "backref"));
    if (info && info.file) line.push(info.file);
    if (!b && !info && !links.length && !refLinks.length) return null;
    var block = details("metadata"), span = el("span");
    block.dataset.page = id;
    if (b) span.appendChild(b);
    span.appendChild(document.createTextNode((b && line.length ? " · " : "") + line.join(" · ")));
    block.firstChild.appendChild(span);
    return block;
  }

  function issuesKind(issues) {
    return issues.querySelector("a.problem") ? "problem" : "warning";
  }

  // the unfolded metadata: problems linking to their lines, else to the page, stats, backlinks, backrefs,
  // file and folder
  function metadataTable(id, info, links, refLinks, issues) {
    var rows = [];
    if (issues) {
      issues = issues.cloneNode(true);
      issues.querySelectorAll("a").forEach(function (a) {
        if (!targetOf(a)) a.setAttribute("href", "#" + id);
      });
      rows.push([plural(issues.children.length, issuesKind(issues)), issues, "issues"]);
    }
    if (info) {
      var minutes = Math.max(1, Math.round((info.words || 0) / READ_WPM));
      rows.push(["Stats", [short(info.words || 0) + " words", short(info.tokens || 0) + " tokens",
                           plural(minutes, "minute")].join(" · ")]);
    }
    if (links.length) rows.push([plural(links.length, "backlink"), backlinks(links)]);
    if (refLinks.length) rows.push([plural(refLinks.length, "backref"), backlinks(refLinks)]);
    if (info && info.file) rows.push(["Filename", info.file]);
    if (info && info.dir) rows.push(["Dir", info.dir]);
    var table = el("table");
    rows.forEach(function (row) {
      var tr = table.insertRow();
      tr.appendChild(el("th", "", row[0]));
      var td = tr.appendChild(el("td", row[2]));
      if (typeof row[1] === "string") td.textContent = row[1];
      else td.appendChild(row[1]);
    });
    return table;
  }

  // links to the linking pages, to the heading a link leads to, or the ref of a backref
  function backlinks(links) {
    var div = el("div");
    links.forEach(function (link, i) {
      var anchor = Array.isArray(link) ? link[0] : link, heading = Array.isArray(link) ? link[1] : "";
      var source = document.getElementById(anchor);
      if (i) div.append(", ");
      div.appendChild(linkTo(anchor, "", (source ? titleOf(source) : anchor) + (heading ? " › " + heading : "")));
    });
    return div;
  }

  function plural(n, word) {
    return n + " " + word + (n === 1 ? "" : "s");
  }

  // front matter as folded line of values unfolding into one table of keys and values:
  // a nested key beside the key above it spanning its rows, a list of maps an item after another;
  // none for title only
  function frontMatterBlock(id, info) {
    var items = frontItems(info);
    var line = Object.keys(items).filter(function (key) { return key !== "title"; }).map(function (key) {
      return frontText(items[key]);
    }).filter(Boolean).join(" · ");
    if (!line) return null;
    var block = details("front-matter" + (info.frontProblem ? " problem" : ""));
    block.dataset.page = id;
    block.firstChild.appendChild(el("span", "", line));
    return block;
  }

  // top level front matter keys with nested maps and lists of maps as such
  function frontItems(info) {
    var items = {}, nested = info.nested || {};
    Object.keys(info.meta).forEach(function (key) { items[key] = key in nested ? nested[key] : info.meta[key]; });
    return items;
  }

  function details(className) {
    var block = el("details", className);
    block.appendChild(el("summary"));
    return block;
  }

  function isMap(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
  }

  // value as one line: its texts joined
  function frontText(value) {
    if (isMap(value)) value = Object.keys(value).map(function (key) { return value[key]; });
    if (Array.isArray(value)) return value.map(frontText).filter(Boolean).join(", ");
    return value === null || value === undefined ? "" : String(value);
  }

  // refs the build resolved in front matter values, null for none
  var refPattern;
  function frontRefPattern() {
    if (refPattern === undefined) {
      var keys = Object.keys(data.refs || {}).sort(function (a, b) { return b.length - a.length; });
      refPattern = keys.length ? new RegExp("(?<![\\w.:/-])(" + keys.map(function (k) {
        return k.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      }).join("|") + ")(?![\\w:-]*\\w)", "g") : null;
    }
    return refPattern;
  }

  // text into cell with the refs the build resolved linked, as refs in the text are
  function refText(cell, text) {
    var pattern = frontRefPattern();
    if (!pattern || !text) { cell.textContent = text; return; }
    var pos = 0;
    text.replace(pattern, function (ref, _, at) {
      var to = data.refs[ref], a = el("a", to[2] ? "ref done" : "ref", ref);
      a.href = to[0];
      if (to[1]) a.title = to[1];
      cell.append(text.slice(pos, at), a);
      pos = at + ref.length;
    });
    cell.append(text.slice(pos));
  }

  function frontTable(items) {
    var rows = frontRows(items, []);
    var depth = Math.max.apply(null, rows.map(function (row) { return row.keys.length; }));
    var spans = new Map(), seen = new Set();
    rows.forEach(function (row) {
      row.keys.forEach(function (node) { spans.set(node.id, (spans.get(node.id) || 0) + 1); });
    });
    var table = el("table");
    rows.forEach(function (row) {
      var tr = table.insertRow();
      if (row.item) tr.className = "item";
      row.keys.forEach(function (node, level) {
        if (seen.has(node.id)) return;
        seen.add(node.id);
        var th = el("th", "", node.key);
        if (spans.get(node.id) > 1) th.rowSpan = spans.get(node.id);
        if (level === row.keys.length - 1 && depth - level > 1) th.colSpan = depth - level;
        tr.appendChild(th);
      });
      refText(tr.appendChild(el("td")), row.text);
    });
    return table;
  }

  // rows of value as {keys, text, item: starts list item}, keys as {id: path, key} from the top one
  function frontRows(value, path) {
    var rows = [];
    if (isMap(value) && Object.keys(value).length) {
      Object.keys(value).forEach(function (key) {
        var at = path.concat([key]), node = { id: JSON.stringify(at), key: key };
        frontRows(value[key], at).forEach(function (row) {
          rows.push({ keys: [node].concat(row.keys), text: row.text, item: row.item });
        });
      });
      return rows;
    }
    if (Array.isArray(value) && value.some(isMap)) {
      value.forEach(function (v, n) {
        frontRows(isMap(v) ? v : { "": v }, path.concat([n])).forEach(function (row, i) {
          rows.push({ keys: row.keys, text: row.text, item: row.item || (n > 0 && i === 0) });
        });
      });
      return rows;
    }
    return [{ keys: [], text: frontText(value), item: false }];
  }

  // code blocks drawing boxes get line height they join at, see pre.box-drawing
  function markBoxDrawing() {
    document.querySelectorAll(".content pre").forEach(function (pre) {
      if (/[\u2500-\u259f]/.test(pre.textContent)) pre.classList.add("box-drawing");
    });
  }

  function titleOf(h) {
    return h.dataset.title || h.textContent;
  }

  // TOC

  // page headers as a tree by their level; the root page is over all and has no entry in the TOC
  function readNodes() {
    var stack = [];
    pages.forEach(function (h) {
      var level = +h.tagName[1];
      while (stack.length && stack[stack.length - 1].level >= level) stack.pop();
      var node = {
        h: h, level: level, parent: stack[stack.length - 1] || null, kids: [], info: data.pages[h.id] || null,
        title: titleOf(h).toLowerCase(), els: Array.prototype.slice.call(boxOf(h).children, 1), li: null, link: null,
        state: "shown", next: "shown"
      };
      if (node.parent) node.parent.kids.push(node);
      nodes.push(node);
      nodeOf.set(h, node);
      stack.push(node);
    });
    built = nodes.filter(function (n) { return !!n.info; });
  }

  // entries of the TOC
  function tocItems() {
    return nodes.filter(function (n) { return n.level > 1 && (!n.parent || n.parent.level === 1); });
  }

  function tocEntry(node, li) {
    node.li = li;
    node.link = linkTo(node.h.id, "entry", titleOf(node.h));
    node.link.title = titleOf(node.h);
    return node.link;
  }

  // a tree of items of the sidebar, the TOC or facets: an li per item with the entry entryOf gives it,
  // a branch folded with a toggle and an ul of its kids, onFlip called when one is folded or unfolded
  function buildTree(ul, items, entryOf, onFlip) {
    items.forEach(function (item) {
      var li = ul.appendChild(el("li"));
      li.appendChild(entryOf(item, li));
      if (!item.kids.length) return;
      var sub = li.appendChild(el("ul"));
      li.classList.add("collapsed");
      li.insertBefore(toggle(li, onFlip), li.firstChild);
      buildTree(sub, item.kids, entryOf, onFlip);
    });
  }

  // the button and the entry of a branch both fold and unfold it, a link entry also goes to its page,
  // a box in the entry does not fold it
  function toggle(li, onFlip) {
    var button = el("button", "toggle", "▼");
    button.type = "button";
    button.setAttribute("aria-label", "Toggle section");
    var flip = function (e) {
      if (e.target.closest(".check")) return;
      li.classList.toggle("collapsed");
      delete li.dataset.auto;
      onFlip(li);
    };
    button.addEventListener("click", flip);
    li.querySelector(":scope > .entry").addEventListener("click", flip);
    return button;
  }

  // one triangle for the whole tree, as a branch has: expands all when any branch is collapsed, else collapses all
  function updateFold() {
    var collapsed = !!toc.querySelector("li.collapsed");
    fold.hidden = !toc.querySelector("li > .toggle");
    fold.classList.toggle("collapsed", collapsed);
    fold.title = collapsed ? "Expand all" : "Collapse all";
    fold.setAttribute("aria-label", fold.title);
  }

  // collapses all for true, expands for false, else flips as the triangle does
  function foldAll(collapse) {
    if (typeof collapse !== "boolean") collapse = !toc.querySelector("li.collapsed");
    toc.querySelectorAll("li > .toggle").forEach(function (button) {
      var li = button.parentNode;
      li.classList.toggle("collapsed", collapse);
      delete li.dataset.auto;
    });
    updateFold();
  }

  var TITLE_TOP = 16;  // of a page title under the top of its section
  var READ_LINE = 80;  // px below the top of the window, a page with its title above it is the one being read

  // section of the page: measuring its top lays out no page far from the window
  function boxOf(h) {
    return h.parentNode;
  }

  // size of a page not drawn yet, by its words, so the scrollbar fits the whole vault before pages are drawn
  function sizePages() {
    var width = content.clientWidth || 800;
    pages.forEach(function (h) {
      var box = boxOf(h), info = data.pages[h.id];
      var height = info ? 230 + 1900 * scale * scale * (1 + space / 1.6) * info.words / width : 70;
      box.style.containIntrinsicSize = "auto " + Math.round(height * (info ? 1 : scale)) + "px";
    });
  }

  // a heading or item jumped to lands below the sticky header of its page: the header is measured
  // just before the jump, measuring every page's header would lay out pages far from the window
  function clearHead(id) {
    var target = id && document.getElementById(id), h = target && pageOf(target);
    if (h && h !== target) boxOf(h).style.setProperty("--head", h.offsetHeight + "px");
  }
  // a page header sticks: above the window it sits at the end of its page, where a jump to it would land,
  // so it stops sticking till the jump is done; then it is at the top of the window, sticking moves it not
  function unstick(id) {
    var h = id && document.getElementById(id);
    if (!h || !h.classList.contains("page")) return;
    h.style.position = "static";
    requestAnimationFrame(function () {
      requestAnimationFrame(function () { h.style.position = ""; });
    });
  }

  // a heading or item lands below its page header, a page where it starts
  function jumpTo(target) {
    clearHead(target.id);
    unstick(target.id);
    target.scrollIntoView();
  }

  // where the title of a page is in the window
  function topOf(h) {
    return boxOf(h).getBoundingClientRect().top + TITLE_TOP;
  }

  // index of the last shown page with its title at most line px below the top of the window, -1 for none
  function pageAt(line) {
    var lo = 0, hi = shownPages.length;
    while (lo < hi) {
      var mid = (lo + hi) >> 1;
      if (topOf(shownPages[mid]) <= line) lo = mid + 1;
      else hi = mid;
    }
    return lo - 1;
  }

  // highlights TOC entry of the page being read, unfolds its branch
  function spy() {
    var current = nodeOf.get(shownPages[Math.max(0, pageAt(READ_LINE))]);
    var a = current ? current.link : null;
    if (a === active) return;
    if (active) active.classList.remove("active");
    active = a;
    toc.querySelectorAll("li[data-auto]").forEach(function (li) {
      if (!a || !li.contains(a)) {
        li.classList.add("collapsed");
        delete li.dataset.auto;
      }
    });
    if (a) {
      for (var li = a.parentNode.parentNode.closest("li"); li && toc.contains(li); li = li.parentNode.closest("li")) {
        if (li.classList.contains("collapsed")) {
          li.classList.remove("collapsed");
          li.dataset.auto = "";
        }
      }
    }
    updateFold();
    if (!a) return;
    a.classList.add("active");
    var r = a.getBoundingClientRect(), t = lists.getBoundingClientRect(), top = t.top + stats.offsetHeight;
    if (r.top < top || r.bottom > t.bottom) {
      lists.scrollTop += r.top - top - (t.bottom - top) / 3;
    }
  }

  // search index: section is text from a heading with id till next one

  function words(text) {
    return text.toLowerCase().match(WORD) || [];
  }

  function buildIndex() {
    sections = [];
    var heads = content.querySelectorAll("h1[id], h2[id], h3[id], h4[id], h5[id], h6[id]");
    var range = document.createRange();
    var page = null;
    for (var i = 0; i < heads.length; i++) {
      var h = heads[i];
      if (h.classList.contains("page")) page = h;
      range.setStartAfter(h);
      if (i + 1 < heads.length) {
        range.setEndBefore(heads[i + 1]);
      } else {
        range.setEnd(content, content.childNodes.length);
      }
      var s = {
        head: h,
        next: heads[i + 1] || null,
        title: titleOf(h),
        page: page,
        text: textOf(range).replace(/\s+/g, " ").trim(),
        headWords: new Set(words(titleOf(h) + " " + (h.dataset.aliases || ""))),
        counts: new Map()
      };
      var index = sections.push(s) - 1;
      s.headWords.forEach(add);
      words(s.text).forEach(add);
    }
    function add(w) {
      var s = sections[index];
      s.counts.set(w, (s.counts.get(w) || 0) + 1);
      var list = vocab.get(w);
      if (!list) vocab.set(w, list = []);
      if (list[list.length - 1] !== index) list.push(index);
    }
  }

  // text of the range without parts added by build, as metadata
  function textOf(range) {
    var frag = range.cloneContents();
    frag.querySelectorAll(".metadata, .problems").forEach(function (el) { el.remove(); });
    return frag.textContent;
  }

  // fuzzy search: exact, prefix, substring, typos and abbreviations of every query word,
  // fuzzy ones only when the word has no exact or prefix matches

  function similarity(t, w) {
    if (w === t) return 1;
    if (w.startsWith(t)) return 0.8 + 0.1 * t.length / w.length;
    if (t.length < 3) return 0;
    if (w.includes(t)) return 0.6;
    if (t.length >= 5) {
      var max = t.length >= 8 ? 2 : 1;
      if (Math.abs(w.length - t.length) <= max) {
        var d = distance(t, w, max);
        if (d <= max) return d == 1 ? 0.55 : 0.4;
      }
      if (w.length > t.length && distance(t, w.slice(0, t.length), 1) <= 1) return 0.45;
    }
    if (t[0] == w[0] && t.length * 2 >= w.length && subsequence(t, w)) return 0.3 * t.length / w.length;
    return 0;
  }

  // edit distance with transpositions, gives up beyond max
  function distance(a, b, max) {
    var prev2 = null, prev = [], cur;
    for (var j = 0; j <= b.length; j++) prev[j] = j;
    for (var i = 1; i <= a.length; i++) {
      cur = [i];
      var low = i;
      for (j = 1; j <= b.length; j++) {
        var cost = a[i - 1] == b[j - 1] ? 0 : 1;
        cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost);
        if (prev2 && i > 1 && j > 1 && a[i - 1] == b[j - 2] && a[i - 2] == b[j - 1]) {
          cur[j] = Math.min(cur[j], prev2[j - 2] + 1);
        }
        low = Math.min(low, cur[j]);
      }
      if (low > max) return max + 1;
      prev2 = prev;
      prev = cur;
    }
    return prev[b.length];
  }

  function subsequence(t, w) {
    var j = 0;
    for (var i = 0; i < w.length && j < t.length; i++) {
      if (w[i] == t[j]) j++;
    }
    return j == t.length;
  }

  function matchTerm(t) {
    var res = termCache.get(t);
    if (res) return res;
    res = [];
    vocab.forEach(function (_, w) {
      var sim = similarity(t, w);
      if (sim > 0) res.push([w, sim]);
    });
    var strong = res.some(function (m) { return m[1] >= 0.8; });
    if (strong) res = res.filter(function (m) { return m[1] >= 0.8; });
    termCache.set(t, res);
    return res;
  }

  // filter: the search box shows only pages matching all its terms, in the order of the full page,
  // folders of shown pages stay by title; a word matches as search does, "text" exactly as written,
  // key:value front matter, in:folder by path or title, is:problem, - before a term negates

  var TOKEN = /(-?)(?:([^\s:"]+):(?:"([^"]*)"?|(\S*))|"([^"]*)"?|(\S+))/g;
  var SPECIAL = ["in", "is"];
  var keyNames = null;  // lowercase key: key as pages have it
  var valueSets = {};  // key: its values in the vault, lowercase
  var folderPaths = null, folderTitles = null;
  var marking = null, saving = null;

  // share of tokens of a page with the pages under it right of its sidebar entry, always on a branch
  // and on a leaf over 5%, on hover on other leaves, tokens beside it on hover; bars from the right edge as dust draws them: the share
  // of an entry over the lighter one of its branch
  function showSizes() {
    nodes.forEach(function (n) {
      if (!n.link) return;
      n.size = sizeOf("tokens");
      if (!n.kids.length) n.size.classList.add("leaf");
      n.link.insertBefore(n.size, n.link.firstChild);
    });
    var all = sizeBy(built);
    nodes.forEach(function (n) {
      if (n.link && n.tokens) n.link.title += "\n" + n.tokens.toLocaleString("en") + " tokens"
        + (n.count > 1 ? " in " + n.count + " pages" : "") + ", " + percent(100 * n.tokens / all) + " of all";
    });
  }

  // shares of the tokens of the given pages: of all, or of those found when filtering
  function sizeBy(matched) {
    var all = 0;
    nodes.forEach(function (n) { n.tokens = 0; n.count = 0; });
    matched.forEach(function (n) {
      var tokens = n.info.tokens || 0;
      all += tokens;
      for (var p = n; p; p = p.parent) {
        p.tokens += tokens;
        p.count++;
      }
    });
    nodes.forEach(function (n) {
      if (!n.size) return;
      n.size.hidden = !n.tokens;
      setSize(n.link, n.size, all ? 100 * n.tokens / all : 0,
              n.parent && n.parent.link && all ? 100 * n.parent.tokens / all : null, short(n.tokens) + " · ");
    });
    return all;
  }

  // size of a tree entry: a span of the text named cls, then the share
  function sizeOf(cls) {
    var size = el("span", "size");
    size.append(el("span", cls), el("span", "share"));
    return size;
  }

  // share of a tree entry, as a bar too over the lighter one of its branch share when given
  function setSize(entry, size, share, branch, text) {
    size.classList.toggle("big", share > 5);
    size.firstChild.textContent = text;
    size.lastChild.textContent = percent(share);
    entry.style.setProperty("--share", share.toFixed(2));
    if (branch === null) entry.style.removeProperty("--branch");
    else entry.style.setProperty("--branch", branch.toFixed(2));
  }

  function percent(p) {
    return (p >= 10 ? Math.round(p) : p >= 0.1 ? p.toFixed(1).replace(/\.0$/, "") : "<0.1") + "%";
  }

  // links to pages, greyed when their page is filtered out: read when filtering first hides a page,
  // links of a metadata table unfolded later are added then
  function refsOf(h) {
    if (!refs) {
      refs = new Map();
      addRefs(content);
    }
    return refs.get(h) || [];
  }

  function addRefs(root) {
    if (!refs) return;
    root.querySelectorAll("a[href^='#']").forEach(function (a) {
      var target = !a.classList.contains("item-anchor") && targetOf(a);
      var page = target && pageOf(target);
      if (!page) return;
      if (!refs.has(page)) refs.set(page, []);
      refs.get(page).push(a);
      a.classList.toggle("off", nodeOf.get(page).state === "hidden");
    });
  }

  function keyOf(name) {
    if (!keyNames) {
      keyNames = new Map();
      SPECIAL.forEach(function (k) { keyNames.set(k, k); });
      data.facets.forEach(function (f) { keyNames.set(f[0].toLowerCase(), f[0]); });
      built.forEach(function (n) {
        Object.keys(n.info.meta).forEach(function (k) { keyNames.set(k.toLowerCase(), k); });
      });
    }
    return keyNames.get(name.toLowerCase()) || null;
  }

  // terms of the box: {kind: key, key, value} | {kind: word, w} | {kind: phrase, text}, with neg, at and raw
  function parse(q) {
    var terms = [], m;
    TOKEN.lastIndex = 0;
    while ((m = TOKEN.exec(q))) {
      var term = { neg: m[1] === "-", at: m.index, raw: m[0] };
      if (m[2] !== undefined) {
        var key = keyOf(m[2]), value = m[3] !== undefined ? m[3] : m[4];
        if (key) {
          if (value) terms.push(Object.assign(term, { kind: "key", key: key, value: value.toLowerCase() }));
          continue;  // key being typed, no value yet
        }
        pushWords(terms, term, m[2] + " " + value);
      } else if (m[5] !== undefined) {
        if (m[5]) terms.push(Object.assign(term, { kind: "phrase", text: m[5] }));
      } else {
        pushWords(terms, term, m[6]);
      }
    }
    return terms;
  }

  function pushWords(terms, term, text) {
    words(text).forEach(function (w) { terms.push(Object.assign({}, term, { kind: "word", w: w })); });
  }

  function valuesOf(node, key) {
    var v = node.info.meta[key];
    if (v === undefined || v === null || v === "") return [];
    return (Array.isArray(v) ? v : [v]).map(function (x) { return String(x).toLowerCase(); });
  }

  function valueSet(key) {
    if (!valueSets[key]) {
      var set = valueSets[key] = new Set();
      built.forEach(function (n) { valuesOf(n, key).forEach(function (v) { set.add(v); }); });
    }
    return valueSets[key];
  }

  // value matches exactly when the vault has it or values nested under it, as tech for tech/action,
  // these too then; else by prefix, so a value being typed already filters; * matches any value
  function matcher(t) {
    if (t.key === "in") return folderMatcher(t.value.replace(/\/+$/, ""));
    if (t.key === "is") return problemMatcher(t.value);
    if (t.value === "*") return function (node) { return valuesOf(node, t.key).length > 0; };
    var set = valueSet(t.key), exact = set.has(t.value);
    if (!exact) set.forEach(function (v) { if (v.startsWith(t.value + "/")) exact = true; });
    return function (node) {
      return valuesOf(node, t.key).some(function (v) { return exact ? isUnder(v, t.value) : v.startsWith(t.value); });
    };
  }

  // whether value v is value or nested under it
  function isUnder(v, value) {
    return v === value || v.startsWith(value + "/");
  }

  function folderMatcher(f) {
    if (!folderPaths) {
      folderPaths = new Set();
      folderTitles = new Set();
      nodes.forEach(function (n) {
        if (n.kids.length) folderTitles.add(n.title);
        if (!n.info) return;
        var parts = n.info.path.toLowerCase().split("/");
        for (var i = 1; i < parts.length; i++) folderPaths.add(parts.slice(0, i).join("/"));
      });
    }
    var exact = folderPaths.has(f) || folderTitles.has(f);
    var like = function (s) { return exact ? s === f : s.startsWith(f); };
    return function (node) {
      var path = node.info.path.toLowerCase();
      var dir = path.slice(0, Math.max(0, path.lastIndexOf("/")));
      if (dir && (exact ? (dir + "/").startsWith(f + "/") : dir.startsWith(f))) return true;
      for (var n = node; n; n = n.parent) {
        if ((n !== node || n.kids.length) && like(n.title)) return true;
      }
      return false;
    };
  }

  function problemMatcher(value) {
    var hit = "problem".startsWith(value) || "problems".startsWith(value);
    return function (node) { return hit && node.info.problems > 0; };
  }

  // section index: count of words or phrase in it
  function textHits(t) {
    if (!sections) buildIndex();
    var res = new Map();
    if (t.kind === "word") {
      t.matches = matchTerm(t.w).map(function (m) { return m[0]; });
      t.matches.forEach(function (w) {
        vocab.get(w).forEach(function (si) { res.set(si, (res.get(si) || 0) + sections[si].counts.get(w)); });
      });
    } else {
      sections.forEach(function (s, si) {
        var n = count(s.text, t.text) + count(s.title, t.text);
        if (n) res.set(si, n);
      });
    }
    return res;
  }

  function count(text, part) {
    var n = 0;
    for (var i = text.indexOf(part); i >= 0; i = text.indexOf(part, i + part.length)) n++;
    return n;
  }

  // terms with what they match: groups of key terms by key, text terms with their sections and pages
  function prepare(terms) {
    var groups = new Map(), texts = [];
    terms.forEach(function (t) {
      if (t.kind === "key") {
        var g = groups.get(t.key);
        if (!g) groups.set(t.key, g = { pos: [], neg: [] });
        (t.neg ? g.neg : g.pos).push(matcher(t));
      } else {
        t.hits = textHits(t);
        t.pages = new Set();
        t.hits.forEach(function (_, si) { t.pages.add(sections[si].page); });
        texts.push(t);
      }
    });
    return { terms: terms, groups: groups, texts: texts };
  }

  // built pages matching all terms, key terms of skipped key left out
  function match(prep, skip) {
    return built.filter(function (node) {
      var ok = true;
      prep.groups.forEach(function (g, key) {
        if (!ok || key === skip) return;
        if (g.pos.length && !g.pos.some(function (f) { return f(node); })) ok = false;
        else if (g.neg.some(function (f) { return f(node); })) ok = false;
      });
      return ok && prep.texts.every(function (t) { return t.pages.has(node.h) !== t.neg; });
    });
  }

  function update() {
    var q = query.value;
    var prep = prepare(parse(q));
    var filtering = prep.terms.length > 0;
    var matched = filtering ? match(prep, null) : built;
    setStates(matched, filtering);
    sizeBy(matched);
    showHits(prep, matched);
    showStats(matched, filtering);
    showFacets(prep, matched, filtering);
    clearTimeout(marking);
    marking = setTimeout(function () { marking = null; markHits(prep); }, 120);
    clearTimeout(saving);
    saving = setTimeout(function () { saveQuery(q); }, 300);
  }

  // shown: page with its text, context: folder of a shown page by title only, hidden
  function setStates(matched, filtering) {
    nodes.forEach(function (n) { n.next = filtering ? "hidden" : "shown"; });
    matched.forEach(function (n) {
      n.next = "shown";
      for (var p = n.parent; p && p.next === "hidden"; p = p.parent) p.next = "context";
    });
    nodes.forEach(function (n) {
      if (n.next === n.state) return;
      if ((n.next === "hidden") !== (n.state === "hidden")) {
        refsOf(n.h).forEach(function (el) { el.classList.toggle("off", n.next === "hidden"); });
      }
      n.state = n.next;
      n.h.hidden = n.state === "hidden";
      boxOf(n.h).hidden = n.h.hidden;
      boxOf(n.h).classList.toggle("context", n.state === "context");
      n.h.classList.toggle("context", n.state === "context");
      n.els.forEach(function (el) { el.hidden = n.state !== "shown"; });
      if (n.li) {
        n.li.hidden = n.state === "hidden";
        n.li.classList.toggle("context", n.state === "context");
      }
    });
    toc.classList.toggle("filtering", filtering);
    content.classList.toggle("filtering", filtering);
    toc.classList.toggle("none", filtering && !matched.length);
    shownPages = pages.filter(function (h) { return nodeOf.get(h).state !== "hidden"; });
    active = undefined;
    toc.querySelectorAll("a.active").forEach(function (a) { a.classList.remove("active"); });
    updateFold();
    spy();
  }

  // sections of shown pages having the words, listed under their page in the sidebar with counts
  function showHits(prep, matched) {
    toc.querySelectorAll(".hits, .count").forEach(function (el) { el.remove(); });
    var counts = sectionCounts(prep);
    if (!counts.size) return;
    var bySection = new Map();
    counts.forEach(function (n, si) {
      var node = nodeOf.get(sections[si].page);
      if (node.state !== "shown") return;
      if (!bySection.has(node)) bySection.set(node, []);
      bySection.get(node).push(si);
    });
    var budget = 400;
    matched.forEach(function (node) {
      var list = bySection.get(node);
      if (!list || !node.link) return;
      node.link.appendChild(countOf(list.reduce(function (a, si) { return a + counts.get(si); }, 0)));
      var ul = el("ul", "hits");
      list.sort(function (a, b) { return a - b; }).forEach(function (si) {
        var s = sections[si];
        if (s.head === node.h || budget <= 0 || ul.children.length >= MAX_HITS) return;
        budget--;
        var a = linkTo(s.head.id, "entry", s.title);
        a.title = s.title;
        a.appendChild(countOf(counts.get(si)));
        ul.appendChild(el("li")).appendChild(a);
      });
      if (ul.children.length) node.link.after(ul);
    });
  }

  function sectionCounts(prep) {
    var counts = new Map();
    prep.texts.forEach(function (t) {
      if (t.neg) return;
      t.hits.forEach(function (n, si) { counts.set(si, (counts.get(si) || 0) + n); });
    });
    return counts;
  }

  function countOf(n) {
    return el("span", "count", n);
  }

  function showStats(matched, filtering) {
    var sum = function (list, key) { return list.reduce(function (a, n) { return a + (n.info[key] || 0); }, 0); };
    var cols = [["pages", matched.length, built.length], ["words", sum(matched, "words"), sum(built, "words")],
                ["tokens", sum(matched, "tokens"), sum(built, "tokens")]];
    var n = sum(matched, "problems");
    counts.textContent = cols.map(function (c) {
      return (filtering ? short(c[1]) + "/" : "") + short(c[2]) + " " + c[0];
    }).join(" · ") + (n ? " · " : "");
    counts.title = cols.map(function (c) { return (filtering ? c[1] + " of " : "") + c[2] + " " + c[0]; }).join(", ");
    problems.hidden = !n;
    problems.textContent = plural(n, "problem");
    var on = parse(query.value).some(isProblemTerm);
    problems.classList.toggle("on", on);
    problems.title = on ? "Show all pages" : "Show only pages with problems";
  }

  function isProblemTerm(t) {
    return t.kind === "key" && t.key === "is" && !t.neg && "problems".startsWith(t.value);
  }

  function short(n) {
    if (n < 1000) return String(n);
    if (n < 10000) return (n / 1000).toFixed(1).replace(/\.0$/, "") + "k";
    return Math.round(n / 1000) + "k";
  }

  // facets: a tree as the sidebar one, a branch for every schema key listing values, an entry per value,
  // values nested with slashes, as tech/action, under their group; an entry has the number and the share
  // of tokens of the pages it finds with the other terms of the box, a box adds it to them or with Shift
  // or right click takes it out, the box of a key the pages having it, key:*; the box of a value under
  // a key or group added or taken out shows it so dimmed; a folded key tells its terms of values;
  // their band counts pages with front matter and with each key, folded it tells their terms

  var OPEN_KEY = "uwiki-open-facets";
  var FOLDED_FILTERS_KEY = "uwiki-folded-filters";
  // {key, path: lowercase value or "" for the key, value: path or * for the key, name, kids, parent, li, box, size, terms}
  var facetEntries = [];

  function buildFacets() {
    var open = parseJson(recall(OPEN_KEY)) || [];
    var items = data.facets.map(function (f) { return { path: "", name: f[0], kids: valueTree(f[1]) }; });
    var link = function (e, key, parent) {
      e.key = key;
      e.parent = parent;
      facetEntries.push(e);
      e.kids.forEach(function (kid) { link(kid, key, e); });
    };
    items.forEach(function (item) { link(item, item.name, null); });
    var entryOf = function (e, li) {
      li.dataset.id = e.key + ":" + e.path;
      e.li = li;
      e.path = e.path.toLowerCase();
      e.value = e.path || "*";
      e.size = sizeOf("pages");
      e.box = el("button", "check");
      e.box.type = "button";
      var div = el("div", "entry");
      div.append(e.size, e.box, e.name);
      if (!e.path) e.terms = div.appendChild(el("span", "terms"));
      return div;
    };
    buildTree(facets, items, entryOf, saveOpen);
    facets.querySelectorAll("li.collapsed").forEach(function (li) {
      if (open.indexOf(li.dataset.id) >= 0) li.classList.remove("collapsed");
    });
    facets.hidden = filters.hidden = !data.facets.length;
    foldFilters(recall(FOLDED_FILTERS_KEY) === "1");
    filters.addEventListener("click", function () {
      foldFilters(!facets.classList.contains("folded"));
      remember(FOLDED_FILTERS_KEY, facets.classList.contains("folded") ? "1" : "0");
    });
    facets.addEventListener("click", function (ev) {
      var e = facetOf(ev.target);
      if (!e || !ev.target.closest(".check") && e.li.querySelector(":scope > ul")) return;
      pick(e, ev.shiftKey);
    });
    facets.addEventListener("contextmenu", function (ev) {
      var e = facetOf(ev.target);
      if (!e) return;
      ev.preventDefault();
      pick(e, true);
    });
  }

  // facets folded into their band or unfolded
  function foldFilters(folded) {
    var button = filters.querySelector(".fold");
    facets.classList.toggle("folded", folded);
    filters.classList.toggle("folded", folded);
    button.classList.toggle("collapsed", folded);
    filters.title = button.title = folded ? "Unfold filters" : "Fold filters";
    button.setAttribute("aria-label", button.title);
  }

  function facetOf(el) {
    var entry = el.closest("#facets .entry");
    return entry && facetEntries.find(function (f) { return f.li === entry.parentNode; });
  }

  function saveOpen() {
    var ids = Array.prototype.map.call(facets.querySelectorAll("li:not(.collapsed) > .toggle"),
      function (button) { return button.parentNode.dataset.id; });
    remember(OPEN_KEY, JSON.stringify(ids));
  }

  // values as a tree of {path, name, kids} split at slashes, in order of first value under each
  function valueTree(values) {
    var root = { kids: [], at: {} };
    values.forEach(function (value) {
      var node = root, path = "";
      value.split("/").forEach(function (name) {
        path = path ? path + "/" + name : name;
        if (!node.at[name]) node.kids.push(node.at[name] = { path: path, name: name, kids: [], at: {} });
        node = node.at[name];
      });
    });
    return root.kids;
  }

  // terms of the key in the box: value or *: "+" or "-"
  function termsOf(prep, key) {
    var res = new Map();
    prep.terms.forEach(function (t) {
      if (t.kind === "key" && t.key === key) res.set(t.value, t.neg ? "-" : "+");
    });
    return res;
  }

  // whether value v of a term is under the entry: a value under its group, any value under its key
  function isBelow(e, v) {
    return e.path ? v.startsWith(e.path + "/") : v !== "*";
  }

  // state of an entry: its own term, else one of a group or key over it, implied
  function stateOf(e, terms) {
    if (terms.has(e.value)) return { sign: terms.get(e.value), implied: false };
    for (var p = e.parent; p; p = p.parent) {
      if (terms.has(p.value)) return { sign: terms.get(p.value), implied: true };
    }
    return { sign: "", implied: false };
  }

  // a click adds the entry, or drops it when added, under an added group or key takes it out instead;
  // out takes it out, or drops it when out; adding drops values under it added, taking out all under it;
  // under a group or key taken out nothing changes
  function pick(e, out) {
    var prep = prepare(parse(query.value)), state = stateOf(e, termsOf(prep, e.key));
    if (state.sign === "-" && state.implied) return;
    var mine = function (t) { return t.kind === "key" && t.key === e.key; };
    var sign = out ? "-" : "+";
    if (state.sign === sign && !state.implied) {
      editTerms(function (t) { return mine(t) && t.value === e.value; });
    } else if (state.sign === "+" && state.implied) {
      editTerms(function () { return false; }, termOf(e.key, e.value, true));
    } else {
      editTerms(function (t) {
        return mine(t) && (t.value === e.value || isBelow(e, t.value) && (out || !t.neg));
      }, termOf(e.key, e.value, out));
    }
  }

  function showFacets(prep, matched, filtering) {
    var keys = new Map(), told = [];
    facetEntries.forEach(function (e) {
      var k = keys.get(e.key);
      if (!k) {
        var others = match(prep, e.key);
        keys.set(e.key, k = {
          others: others, terms: termsOf(prep, e.key),
          tokens: others.reduce(function (a, n) { return a + (n.info.tokens || 0); }, 0)
        });
      }
      var n = 0, tokens = 0;
      k.others.forEach(function (node) {
        var values = valuesOf(node, e.key);
        if (e.path ? values.some(function (v) { return isUnder(v, e.path); }) : values.length) {
          n++;
          tokens += node.info.tokens || 0;
        }
      });
      e.share = k.tokens ? 100 * tokens / k.tokens : 0;
      var entry = e.size.parentNode;
      // a key is no entry of a tree of pages: no bar of its own nor as branch of its values
      setSize(entry, e.size, e.share, e.parent && e.parent.path ? e.parent.share : null, n + (tokens ? " · " : ""));
      if (!e.path) entry.style.removeProperty("--share");
      if (!tokens) e.size.lastChild.textContent = "";
      entry.title = e.key + ":" + e.value + "\n" + plural(n, "page") + ", "
        + tokens.toLocaleString("en") + " tokens, " + percent(e.share) + " of tokens";
      entry.classList.toggle("zero", !n);
      var state = stateOf(e, k.terms), sign = state.sign;
      var partial = !sign && Array.from(k.terms.keys()).some(function (v) { return isBelow(e, v); });
      e.box.textContent = sign === "+" ? "+" : sign === "-" ? "−" : "";
      e.box.className = "check" + (sign === "+" ? " on" : sign === "-" ? " out" : partial ? " partial" : "")
        + (state.implied ? " implied" : "");
      e.box.title = state.implied ? (sign === "+" ? "In with its group, click to take it out" : "Out with its group")
        : sign === "+" ? "Drop it, Shift click to take it out" : sign === "-" ? "Drop it, click to add it"
        : "Add it, Shift click to take it out";
      e.box.setAttribute("aria-label", e.key + ":" + e.value + " " + (sign === "+" ? "in" : sign === "-" ? "out" : "any"));
      if (!e.path) {
        var signOf = function (t) { return t[1] === "-" ? "−" : "+"; };
        var values = Array.from(k.terms).filter(function (t) { return t[0] !== "*"; });
        e.terms.textContent = values.map(function (t) { return signOf(t) + t[0]; }).join(" ");
        if (k.terms.has("*")) told.push(signOf(["*", k.terms.get("*")]) + e.key);
        if (values.length) told.push(e.key + " " + e.terms.textContent);
      }
    });
    filters.querySelector(".stats").textContent = facetStats(matched, filtering);
    filters.lastChild.textContent = told.join(" · ");
  }

  // pages with front matter and with each key, found of all when filtering
  function facetStats(matched, filtering) {
    var count = function (pages, key) {
      return pages.filter(function (n) {
        return key ? valuesOf(n, key).length > 0 : Object.keys(n.info.meta).length > 0;
      }).length;
    };
    var of = function (key) {
      return (filtering ? short(count(matched, key)) + "/" : "") + short(count(built, key));
    };
    return of(null) + " frontmatters: " + data.facets.map(function (f) { return of(f[0]) + " " + f[0]; }).join(" · ");
  }

  function termOf(key, value, neg) {
    return (neg ? "-" : "") + key + ":" + (/[\s"]/.test(value) ? '"' + value + '"' : value);
  }

  // drops terms of the box that drop takes, then adds term when given
  function editTerms(drop, term) {
    var q = query.value;
    parse(q).filter(drop).reverse().forEach(function (t) { q = q.slice(0, t.at) + q.slice(t.at + t.raw.length); });
    q = q.replace(/\s+/g, " ").trim();
    setQuery(term ? (q + " " + term).trim() : q);
  }

  function setQuery(q) {
    query.value = q;
    update();
  }

  // adds key:value to the box, or removes it when there, or terms same as it when given
  function toggleTerm(key, value, same) {
    var found = same || function (t) {
      return t.kind === "key" && t.key === key && !t.neg && t.value === value.toLowerCase();
    };
    if (parse(query.value).some(found)) editTerms(found);
    else editTerms(function () { return false; }, termOf(key, value, false));
  }

  // marks of words and phrases in text of shown pages, Enter and Shift+Enter go through them

  function markHits(prep) {
    clearMarks();
    marks = [];
    markAt = -1;
    var counts = sectionCounts(prep);
    if (!counts.size) return;
    var hitWords = new Set(), phrases = [];
    prep.texts.forEach(function (t) {
      if (t.neg) return;
      if (t.kind === "word") t.matches.forEach(function (w) { hitWords.add(w); });
      else phrases.push(t.text);
    });
    var range = document.createRange();
    counts.forEach(function (_, si) {
      var s = sections[si];
      if (nodeOf.get(s.page).state !== "shown") return;
      range.setStartBefore(s.head);
      if (s.next) range.setEndBefore(s.next);
      else range.setEnd(content, content.childNodes.length);
      var texts = [];
      var walker = document.createTreeWalker(content, NodeFilter.SHOW_TEXT);
      walker.currentNode = s.head;
      while (walker.nextNode() && range.intersectsNode(walker.currentNode)) {
        var parent = walker.currentNode.parentNode;
        if (!parent.closest(".metadata, .problems, .front-matter, .crumb, .item-anchor, .mermaid")) {
          texts.push(walker.currentNode);
        }
      }
      texts.forEach(function (node) {
        var frag = markUp(node.data, hitWords, phrases);
        if (frag) node.parentNode.replaceChild(frag, node);
      });
    });
    marks = Array.prototype.slice.call(content.querySelectorAll("mark.hit"));
  }

  // text with words of the set and phrases wrapped in <mark>, null when there are none
  function markUp(text, hitWords, phrases) {
    var spans = [];
    phrases.forEach(function (p) {
      for (var i = text.indexOf(p); i >= 0; i = text.indexOf(p, i + p.length)) spans.push([i, i + p.length]);
    });
    var pos = 0;
    text.split(WORD_SPLIT).forEach(function (part, i) {
      if (i % 2 && hitWords.has(part.toLowerCase())) spans.push([pos, pos + part.length]);
      pos += part.length;
    });
    if (!spans.length) return null;
    spans.sort(function (a, b) { return a[0] - b[0] || b[1] - a[1]; });
    var frag = document.createDocumentFragment(), at = 0;
    spans.forEach(function (span) {
      if (span[0] < at) return;
      if (span[0] > at) frag.append(text.slice(at, span[0]));
      frag.appendChild(el("mark", "hit", text.slice(span[0], span[1])));
      at = span[1];
    });
    if (at < text.length) frag.append(text.slice(at));
    return frag;
  }

  function clearMarks() {
    content.querySelectorAll("mark.hit").forEach(function (mark) {
      var parent = mark.parentNode;
      parent.replaceChild(document.createTextNode(mark.textContent), mark);
      parent.normalize();
    });
    renderMarked();
  }

  // next or previous mark from the last one gone to, else from the top of the window;
  // without marks next or previous shown page
  function step(dir) {
    if (marking) {
      clearTimeout(marking);
      marking = null;
      markHits(prepare(parse(query.value)));
    }
    var list = marks.length ? marks : shownPages;
    if (!list.length) return;
    var cur = marks.length && markAt >= 0 ? markAt : -1;
    if (cur >= 0) {
      cur = (cur + dir + list.length) % list.length;
    } else {
      cur = dir > 0 ? list.length - 1 : 0;
      for (var i = 0; i < list.length; i++) {
        var top = marks.length ? list[i].getBoundingClientRect().top : topOf(list[i]);
        if (dir > 0 && top > 90) { cur = i; break; }
        if (dir < 0 && top < 0) cur = i;
      }
    }
    if (marks.length) {
      if (markAt >= 0) marks[markAt].classList.remove("current");
      markAt = cur;
      marks[cur].classList.add("current");
      var details = marks[cur].closest("details");
      if (details) details.open = true;
      marks[cur].scrollIntoView({ block: "center" });
    } else {
      list[cur].scrollIntoView({ block: "start" });
    }
  }

  // Escape drops words and phrases first, key terms next
  function escape() {
    var q = query.value;
    var terms = parse(q);
    if (terms.some(function (t) { return t.kind !== "key"; })) {
      setQuery(terms.filter(function (t) { return t.kind === "key"; }).map(function (t) { return t.raw; }).join(" "));
    } else if (q) {
      setQuery("");
    } else {
      query.blur();
      document.body.classList.remove("nav-open");
    }
  }

  // the box is in the URL, ?q=, so a link or reload shows the same pages
  function saveQuery(q) {
    try {
      var url = new URL(location.href);
      if (q.trim()) url.searchParams.set(URL_KEY, q.trim());
      else url.searchParams.delete(URL_KEY);
      if (url.href !== location.href) history.replaceState(history.state, "", url.href);
    } catch (e) {}
  }

  function restoreQuery() {
    var q = null;
    try {
      q = new URL(location.href).searchParams.get(URL_KEY);
    } catch (e) {}
    if (q) query.value = q;
    update();
    if (q && location.hash) {
      var target = document.getElementById(hashId(location.hash));
      if (target) jumpTo(target);
    }
  }

  // the place read is kept in the history entry as the page at the top of the window and how far into it:
  // the browser itself keeps pixels, and with sizes of pages estimated till drawn these are another place
  // once the wiki is opened again, by a reload, a step back or a tab restored; steps back and forward within
  // the open wiki return to it too, the browser may go to the hash of the entry instead
  var SAVE_DELAY = 200;

  function placeRead() {
    var at = { top: window.scrollY }, h = shownPages[pageAt(TITLE_TOP)];
    if (h) {
      at.page = h.id;
      at.offset = -boxOf(h).getBoundingClientRect().top;
    }
    return at;
  }

  function bindPlace() {
    var USER = ["wheel", "touchstart", "pointerdown", "keydown"];
    var timer = null, restoring = null;
    function save() {
      clearTimeout(timer);
      timer = null;
      if (restoring) return;
      try {
        history.replaceState(Object.assign({}, history.state, { place: placeRead() }), "");
      } catch (e) {}
    }
    window.addEventListener("scroll", function () {
      clearTimeout(timer);
      timer = setTimeout(save, SAVE_DELAY);
    }, { passive: true });
    window.addEventListener("pagehide", save);
    document.addEventListener("visibilitychange", function () { if (document.hidden) save(); });
    // a link followed leaves the entry before the timer saves it
    document.addEventListener("click", function (e) { if (e.target.closest && e.target.closest("a[href]")) save(); }, true);

    function done() {
      if (!restoring) return;
      restoring = null;
      history.scrollRestoration = "auto";
      save();
    }
    USER.forEach(function (type) { window.addEventListener(type, done, { capture: true, passive: true }); });
    // pages drawn near the window get their real sizes and move the page, so a few frames correct the scroll
    function restore(frames, then) {
      var saved = restoring;
      if (!saved) return;
      var h = saved.page && document.getElementById(saved.page);
      var off = h ? boxOf(h).getBoundingClientRect().top + saved.offset : (saved.top || 0) - window.scrollY;
      if (Math.abs(off) >= 1) window.scrollBy(0, off);
      if (frames > 0) requestAnimationFrame(function () { if (restoring === saved) restore(frames - 1, then); });
      else if (then) then();
    }
    // comes for a link followed too, its new entry has no place yet
    window.addEventListener("popstate", function (e) {
      var place = e.state && e.state.place, h = place && place.page && document.getElementById(place.page);
      restoring = h && boxOf(h).hidden ? null : place || null; // a page the search hides has no place
      history.scrollRestoration = "auto"; // the page may be still loading
      restore(10, done);
    });

    restoring = history.state && history.state.place;
    if (!restoring) return;
    // the browser would scroll to its pixels or to the hash till the page is loaded
    history.scrollRestoration = "manual";
    restore(5);
    if (document.readyState === "complete") restore(10, done);
    else window.addEventListener("load", function () { restore(10, done); });
  }

  // hover preview: a vault link shows its page or section in a popover, cloned from this page,
  // links in it preview too, up to MAX_PREVIEWS deep; mouse only, touch taps follow links

  var PREVIEW_DELAY = 350;
  var CLOSE_DELAY = 300;
  var MAX_PREVIEWS = 3;
  var previews = [];
  var openTimer = null;

  function bindPreviews() {
    document.addEventListener("pointerover", function (e) {
      if (e.pointerType !== "mouse") return;
      var a = previewLink(e.target);
      if (!a || a.contains(e.relatedTarget)) return;
      var level = levelOf(a);
      clearTimeout(openTimer);
      if (level >= MAX_PREVIEWS || (previews[level] && previews[level].link === a)) {
        if (previews[level]) cancelClose(level);
        return;
      }
      openTimer = setTimeout(function () { openPreview(a, level); }, PREVIEW_DELAY);
    });
    document.addEventListener("pointerout", function (e) {
      if (e.pointerType !== "mouse") return;
      var a = previewLink(e.target);
      if (!a || a.contains(e.relatedTarget)) return;
      clearTimeout(openTimer);
      var level = levelOf(a);
      if (previews[level] && previews[level].link === a) scheduleClose(level);
    });
    document.addEventListener("click", function (e) {
      // after the click, so a link in a popover is still there to follow
      if (previews.length && (!e.target.closest(".preview") || e.target.closest("a"))) {
        setTimeout(function () { closePreviews(0); });
      }
    });
    document.addEventListener("keydown", function (e) {
      if (e.key == "Escape" && previews.length) closePreviews(0);
    });
  }

  function previewLink(el) {
    var a = el.closest && el.closest("a[href^='#'], a.ref-def");
    if (!a || !a.closest("main.content, .preview, #sidebar") || a.closest(".preview-title")) return null;
    if (a.classList.contains("ref-def")) return backrefsTo(defOf(a)).length ? a : null;
    var target = targetOf(a);
    target = target && target.closest(HEADINGS + ", li, tr");
    return target && content.contains(target) && !a.classList.contains("item-anchor") ? a : null;
  }

  // popover the link is in, 0 for links in the page
  function levelOf(a) {
    var box = a.closest(".preview");
    for (var i = 0; i < previews.length; i++) {
      if (previews[i].el === box) return i + 1;
    }
    return 0;
  }

  function openPreview(a, level) {
    closePreviews(level);
    var box = a.classList.contains("ref-def") ? backrefsBox(a) : previewBox(a);
    var fit = function () { box.classList.toggle("long", box.scrollHeight > box.clientHeight + 1); };
    document.body.appendChild(box);
    fit();
    place(box, a);
    box.addEventListener("toggle", fit, true);  // unfolding metadata or front matter makes it longer
    var p = { el: box, link: a, timer: null };
    previews[level] = p;
    box.addEventListener("pointerenter", function () { cancelClose(previews.indexOf(p)); });
    box.addEventListener("pointerleave", function (e) {
      if (e.pointerType === "mouse") scheduleClose(previews.indexOf(p));
    });
  }

  // the section a link leads to
  function previewBox(a) {
    var target = targetOf(a);
    // a ref in a heading, as where it is defined, previews its section
    if (target.matches(".ref-def, .ref")) target = target.closest(HEADINGS) || target;
    var box = el("div", "preview"), title = el("a", "preview-title", previewTitle(target));
    title.href = a.getAttribute("href");
    var crumb = crumbOf(pageOf(target));
    if (crumb) title.prepend(el("span", "preview-crumb", crumb));
    // a page's metadata and front matter, folded, float right of its title as in its header
    var head = box.appendChild(el("div", "content preview-head"));
    asidesOf(target).forEach(function (node) {
      var copy = node.cloneNode(true);
      copy.open = false;
      head.appendChild(copy);
    });
    head.appendChild(title);
    var body = box.appendChild(el("div", "content preview-body"));
    sectionOf(target).forEach(function (node) {
      var copy = node.cloneNode(true);
      copy.removeAttribute("id");
      copy.hidden = false;
      // a diagram's styles and arrows refer to ids in its svg
      copy.querySelectorAll("[id]:not(svg, svg *)").forEach(function (n) { n.removeAttribute("id"); });
      body.appendChild(copy);
    });
    codeBlocks(body).forEach(renderCode);
    return box;
  }

  // anchor of the definition a ref or definition is of: an external one links its url, data-def names it
  function defOf(a) {
    return a.dataset.def || a.getAttribute("href").slice(1);
  }

  // backrefs of a ref definition: where the page refs to it, each with the words around it,
  // then the pages naming it in front matter
  function backrefsBox(a) {
    var id = defOf(a), found = backrefsTo(id);
    var box = el("div", "preview backrefs"), title = box.appendChild(el("div", "preview-title"));
    title.append(el("span", "preview-crumb", plural(found.length, "backref")), a.textContent);
    var list = box.appendChild(el("ul"));
    found.forEach(function (at, i) {
      var li = list.appendChild(el("li")), link = li.appendChild(el("a")), words = "";
      if (Array.isArray(at)) {
        var page = document.getElementById(at[0]);
        link.href = "#" + at[0];
        link.textContent = (page ? titleOf(page) : at[0]) + " › " + at[1];
        words = frontText(frontItems(data.pages[at[0]])[at[1]]);
      } else {
        if (!at.id) at.id = id + "--by-" + (i + 1);
        link.href = "#" + at.id;
        link.textContent = placeOf(at);
        words = around(at);
      }
      if (words) li.appendChild(el("span", "", words));
    });
    return box;
  }

  // places refs to the definition at id are: the first ref in each item, row, paragraph or heading,
  // metadata aside, then [page id, key] of front matter values naming such a ref
  function backrefsTo(id) {
    var res = [], blocks = new Set(), at = CSS.escape(id);
    content.querySelectorAll('a.ref[href="#' + at + '"], a.ref[data-def="' + at + '"]').forEach(function (a) {
      var block = blockOf(a);
      if (a.closest(".metadata, .front-matter") || blocks.has(block)) return;
      blocks.add(block);
      res.push(a);
    });
    return res.concat(frontRefsTo()["#" + id] || []);
  }

  var frontRefs = null;  // href: [[page id, key]] of front matter values with refs to the definition there
  function frontRefsTo() {
    if (!frontRefs) {
      frontRefs = {};
      var pattern = frontRefPattern();
      Object.keys(pattern ? data.pages : {}).forEach(function (page) {
        var items = frontItems(data.pages[page]);
        Object.keys(items).forEach(function (key) {
          var seen = new Set();
          (frontText(items[key]).match(pattern) || []).forEach(function (ref) {
            var href = data.refs[ref][3] || data.refs[ref][0];
            if (href[0] !== "#" || seen.has(href)) return;
            seen.add(href);
            (frontRefs[href] = frontRefs[href] || []).push([page, key]);
          });
        });
      });
    }
    return frontRefs;
  }

  // page and heading el is under: Page › Heading
  function placeOf(a) {
    var page = pageOf(a), h = a.closest(HEADINGS), n = a;
    if (!h) {
      while (n.parentElement !== boxOf(page)) n = n.parentElement;
      while (n !== page && !n.matches(HEADINGS)) n = n.previousElementSibling;
      h = n;
    }
    return titleOf(page) + (h === page ? "" : " › " + h.textContent);
  }

  function blockOf(a) {
    return a.closest(HEADINGS + ", .callout-title") || a.closest("li, tr")
      || a.closest("p, dd, blockquote") || a;
  }

  // words around a ref in its item, row or paragraph, sublists left out, none where it is a heading
  var AROUND = 60;
  function around(a) {
    var block = blockOf(a);
    if (block === a || block.matches(HEADINGS)) return "";
    var copy = block.cloneNode(true);
    copy.querySelectorAll("ul, ol, .item-anchor").forEach(function (n) { n.remove(); });
    var mark = copy.querySelector("#" + CSS.escape(a.id));
    if (mark) mark.textContent = "\u0000" + mark.textContent;
    var text = (block.tagName === "TR" ? Array.prototype.map.call(copy.cells, function (c) { return c.textContent; })
      .join(" · ") : copy.textContent).replace(/\s+/g, " ").trim();
    var at = Math.max(0, text.indexOf("\u0000"));
    text = text.replace("\u0000", "");
    var start = Math.max(0, at - AROUND), end = Math.min(text.length, at + a.textContent.length + AROUND);
    return (start ? "…" : "") + text.slice(start, end).trim() + (end < text.length ? "…" : "");
  }

  // metadata and front matter of a page
  function asidesOf(target) {
    if (!target.classList.contains("page")) return [];
    return Array.prototype.slice.call(target.querySelectorAll(":scope > .metadata, :scope > .front-matter"));
  }

  // page: its text till next page; section: till next heading of same or higher level
  function sectionOf(target) {
    if (target.tagName === "A") {
      var row = target.closest("li, tr");
      if (row.tagName === "LI") return [row];
      // a table row under its table's head
      var table = row.closest("table").cloneNode(false), head = row.closest("table").tHead;
      if (head) table.appendChild(head.cloneNode(true));
      table.appendChild(el("tbody")).appendChild(row.cloneNode(true));
      return [table];
    }
    var found = [];
    var page = target.classList.contains("page");
    var level = +target.tagName[1];
    for (var n = target.nextElementSibling; n; n = n.nextElementSibling) {
      if (!page && n.matches(HEADINGS) && +n.tagName[1] <= level) break;
      found.push(n);
    }
    return found;
  }

  function previewTitle(target) {
    var page = pageOf(target);
    if (target === page) return titleOf(page);
    var item = target.tagName === "A" && !target.matches(".ref-def, .ref") && target.closest("li").querySelector(".item-anchor");
    return titleOf(page) + " › " + (item ? item.dataset.item : target.textContent);
  }

  // folders of the page as its header shows them, so a preview tells where the link leads
  function crumbOf(page) {
    var crumb = page && page.querySelector(":scope > .crumb");
    return crumb ? crumb.textContent : "";
  }

  // header of the page an element is in or is, null for one outside the pages
  function pageOf(node) {
    var box = node.closest(".content > section");
    return box && box.firstElementChild;
  }

  // under the link, above it when there is no room below, inside the window;
  // a sidebar link's beside the sidebar, so the entries around the link stay in sight
  function place(box, a) {
    var r = a.getClientRects()[0] || a.getBoundingClientRect();
    var h = box.offsetHeight, w = box.offsetWidth;
    var width = document.documentElement.clientWidth;
    var side = a.closest("#sidebar") ? sidebar.getBoundingClientRect().right + 8 : -1;
    var top, left;
    if (side >= 0 && side + w <= width - 8) {
      top = Math.max(8, Math.min(r.top - 10, window.innerHeight - h - 8));
      left = side;
    } else {
      top = r.bottom + 6;
      if (top + h > window.innerHeight && r.top - h - 6 > 0) top = r.top - h - 6;
      left = Math.max(8, Math.min(r.left, width - w - 8));
    }
    box.style.top = top + window.scrollY + "px";
    box.style.left = left + window.scrollX + "px";
  }

  function scheduleClose(level) {
    var p = previews[level];
    if (!p) return;
    clearTimeout(p.timer);
    p.timer = setTimeout(function () { closePreviews(level); }, CLOSE_DELAY);
  }

  // pointer over a popover keeps it and the ones it opened from
  function cancelClose(level) {
    for (var i = 0; i <= level && i < previews.length; i++) {
      clearTimeout(previews[i].timer);
    }
  }

  function closePreviews(level) {
    while (previews.length > level) {
      var p = previews.pop();
      clearTimeout(p.timer);
      p.el.remove();
    }
  }

  // code blocks are highlighted and mermaid diagrams drawn as they near the window, by libraries loaded
  // from CDNs on first need; offline they stay as written

  var PRISM = "https://cdnjs.cloudflare.com/ajax/libs/prism/1.30.0/";
  var MERMAID = "https://cdn.jsdelivr.net/npm/mermaid@12.2.0/dist/mermaid.esm.min.mjs";
  var PLAIN = /^(text|txt|plain|plaintext)$/;
  var codeObserver = null;
  var prism = null, mermaid = null;  // promises of loaded libraries
  var marked = [];  // blocks that came near with search marks in them, rendering would drop the marks
  var diagrams = 0;

  function bindCode() {
    if (!("IntersectionObserver" in window)) return;
    codeObserver = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (!e.isIntersecting) return;
        codeObserver.unobserve(e.target);
        renderCode(e.target);
      });
    }, { rootMargin: "400px 0px" });
    codeBlocks(content).forEach(function (pre) { codeObserver.observe(pre); });
  }

  function codeBlocks(root) {
    return Array.prototype.filter.call(root.querySelectorAll("pre:not([data-rendered])"), function (pre) {
      var lang = langOf(pre);
      return lang && !PLAIN.test(lang);
    });
  }

  function langOf(pre) {
    var code = pre.querySelector(":scope > code");
    var m = code && /(?:^|\s)language-(\S+)/.exec(code.className);
    return m ? m[1] : "";
  }

  function renderCode(pre) {
    if (pre.querySelector("mark.hit")) {
      marked.push(pre);
      return;
    }
    pre.dataset.rendered = "";
    if (langOf(pre) === "mermaid") draw(pre);
    else highlight(pre.firstElementChild);
  }

  function renderMarked() {
    if (codeObserver) marked.splice(0).forEach(function (pre) { codeObserver.observe(pre); });
  }

  function highlight(code) {
    loadPrism().then(function (Prism) { Prism.highlightElement(code); }, function () {});
  }

  function loadPrism() {
    if (!prism) {
      window.Prism = { manual: true };
      prism = loadScript(PRISM + "components/prism-core.min.js").then(function () {
        return loadScript(PRISM + "plugins/autoloader/prism-autoloader.min.js");
      }).then(function () {
        window.Prism.plugins.autoloader.languages_path = PRISM + "components/";
        return window.Prism;
      });
    }
    return prism;
  }

  function loadScript(src) {
    return new Promise(function (resolve, reject) {
      var s = el("script");
      s.src = src;
      s.onload = resolve;
      s.onerror = reject;
      document.head.appendChild(s);
    });
  }

  function draw(pre) {
    loadMermaid().then(function (m) {
      return m.render("mermaid-" + ++diagrams, pre.textContent);
    }).then(function (out) {
      var div = el("div", "mermaid");
      div.innerHTML = out.svg;
      pre.replaceWith(div);
    }, function () {});
  }

  function loadMermaid() {
    if (!mermaid) {
      mermaid = import(MERMAID).then(function (mod) {
        var light = window.matchMedia("(prefers-color-scheme: light)").matches;
        mod.default.initialize({ startOnLoad: false, theme: light ? "default" : "dark" });
        return mod.default;
      });
    }
    return mermaid;
  }

  // numbered list items show their number on hover, a click copies the link to the item;
  // the anchor's id ends with the number path, the page links the anchor to itself

  function bindItems() {
    content.querySelectorAll(".item-anchor").forEach(function (a) {
      a.setAttribute("href", "#" + a.id);
      var m = /--(\d+(?:\.\d+)*)$/.exec(a.id);
      if (m) a.dataset.item = m[1];
    });
    content.addEventListener("click", function (e) {
      var a = e.target.closest(".item-anchor, .ref-def[href^='#']");
      if (!a) return;
      e.preventDefault();
      history.replaceState(history.state, "", a.getAttribute("href"));
      var done = function () {
        a.classList.add("copied");
        setTimeout(function () { a.classList.remove("copied"); }, 1200);
      };
      try {
        navigator.clipboard.writeText(location.href).then(done, function () {});
      } catch (err) {}
    });
  }

  // sidebar width: dragging its edge sets it, double click restores the default, remembered per browser

  function bindResize() {
    var WIDTH_KEY = "uwiki-sidebar-width";
    var handle = document.getElementById("resize");
    var root = document.documentElement;
    var setWidth = function (px) {
      var max = Math.max(200, window.innerWidth * 0.7);
      root.style.setProperty("--sidebar-width", Math.round(Math.min(Math.max(px, 160), max)) + "px");
    };
    if (+recall(WIDTH_KEY)) setWidth(+recall(WIDTH_KEY));
    var dragging = false;
    handle.addEventListener("pointerdown", function (e) {
      if (e.button !== 0) return;
      e.preventDefault();
      dragging = true;
      handle.setPointerCapture(e.pointerId);
      document.body.classList.add("resizing");
    });
    handle.addEventListener("pointermove", function (e) {
      if (dragging) setWidth(e.clientX);
    });
    handle.addEventListener("lostpointercapture", function () {
      if (!dragging) return;
      dragging = false;
      document.body.classList.remove("resizing");
      remember(WIDTH_KEY, parseInt(root.style.getPropertyValue("--sidebar-width"), 10));
    });
    handle.addEventListener("dblclick", function () {
      root.style.removeProperty("--sidebar-width");
      remember(WIDTH_KEY, null);
    });
  }

  // text size and line spacing of pages and previews: buttons by the title and + - < > keys step them,
  // 0 restores both, remembered per browser; the text at the top of the window stays there

  var SCALE_KEY = "uwiki-text-scale", SPACE_KEY = "uwiki-line-space";
  var MIN_SCALE = 0.6, MAX_SCALE = 2;
  var MIN_SPACE = -0.4, MAX_SPACE = 1;  // added to the line height of 1.6
  var scale = 1, space = 0;

  function bindZoom() {
    setScale(+recall(SCALE_KEY) || 1);
    setSpace(+recall(SPACE_KEY) || 0);
    document.getElementById("smaller").addEventListener("click", function () { zoom(-1, 0); });
    document.getElementById("larger").addEventListener("click", function () { zoom(1, 0); });
    document.getElementById("_tighter").addEventListener("click", function () { zoom(0, -1); });
    document.getElementById("_looser").addEventListener("click", function () { zoom(0, 1); });
  }

  // a step is a tenth of the default size or of a line; no step at all restores both
  function zoom(size, lines) {
    var next = size ? Math.round(scale * 10 + size) / 10 : lines ? scale : 1;
    var gap = lines ? Math.round(space * 10 + lines) / 10 : size ? space : 0;
    next = Math.min(MAX_SCALE, Math.max(MIN_SCALE, next));
    gap = Math.min(MAX_SPACE, Math.max(MIN_SPACE, gap));
    if (next === scale && gap === space) return;
    var anchor = textAtTop();
    var top = anchor && anchor.getBoundingClientRect().top;
    setScale(next);
    setSpace(gap);
    sizePages();
    if (anchor) window.scrollBy(0, anchor.getBoundingClientRect().top - top);
    remember(SCALE_KEY, scale === 1 ? null : scale);
    remember(SPACE_KEY, space === 0 ? null : space);
  }

  // element of page text near the top of the window, under the sticky header of its page
  function textAtTop() {
    var x = content.getBoundingClientRect().left + content.clientWidth / 2, y = 40;
    var el = document.elementFromPoint(x, y);
    var head = el && el.closest(".content > section > .page");
    if (head) el = document.elementFromPoint(x, head.getBoundingClientRect().bottom + 8);
    return el && content.contains(el) && el !== content && !el.closest(".page") ? el : null;
  }

  function setScale(s) {
    scale = Math.min(MAX_SCALE, Math.max(MIN_SCALE, s));
    setStep("--text-scale", scale, 1, "smaller", scale <= MIN_SCALE, "larger", scale >= MAX_SCALE);
  }

  function setSpace(s) {
    space = Math.min(MAX_SPACE, Math.max(MIN_SPACE, s));
    setStep("--line-space", space, 0, "_tighter", space <= MIN_SPACE, "_looser", space >= MAX_SPACE);
  }

  // the style property unless at its default, its buttons disabled at the ends
  function setStep(property, value, normal, less, atMin, more, atMax) {
    var style = document.documentElement.style;
    if (value === normal) style.removeProperty(property);
    else style.setProperty(property, value);
    document.getElementById(less).disabled = atMin;
    document.getElementById(more).disabled = atMax;
  }

  // help: ? or the button by the title opens it, Esc, a click outside or another ? closes it;
  // a [data-open] button in a box opens that box over it, Esc goes back;
  // the build time shows in local time with how long ago it was

  var helpBox = document.getElementById("_help_box");

  function bindHelp() {
    var button = document.getElementById("_help");
    if (!helpBox.showModal) {
      button.hidden = true;
      return;
    }
    KEYS["?"] = function () {
      if (helpBox.open) closeBoxes();
      else openBox(helpBox);
    };
    button.addEventListener("click", function () { openBox(helpBox); });
    document.querySelectorAll("dialog.box").forEach(function (box) {
      box.addEventListener("click", function (e) {
        var opener = e.target.closest("[data-open]");
        if (opener) openBox(document.getElementById(opener.dataset.open));
        else if (e.target === box || e.target.closest(".close")) box.close();
      });
    });
  }

  function openBox(box) {
    if (previews.length) closePreviews(0);
    var time = box.querySelector("time");
    if (time) showBuilt(time);
    codeBlocks(box).forEach(renderCode);  // config as TOML, highlighted once
    box.showModal();
    (box.querySelector("input") || box).focus();  // the box, not its close button, so no focus ring on open
  }

  function closeBoxes() {
    document.querySelectorAll("dialog.box[open]").forEach(function (box) { box.close(); });
  }

  // go to page: Ctrl K opens a box finding pages and folders by letters of their names in order,
  // the best first: title matches over alias ones over path ones, whole words and starts of words
  // over scattered letters; a page the search hides is shown by clearing the search

  var GOTO_MAX = 50;  // entries listed
  var gotoBox = null, gotoInput = null, gotoList = null, gotoAt = 0;
  var gotoItems = null;  // [{node, title, aliases, path}], made on first open

  function bindGoto() {
    gotoBox = document.getElementById("_goto_box");
    if (!gotoBox.showModal) return;
    gotoInput = gotoBox.querySelector("input");
    gotoList = gotoBox.querySelector("ul");
    gotoInput.addEventListener("input", function () { listGoto(gotoInput.value); });
    gotoInput.addEventListener("keydown", function (e) {
      var down = e.key == "ArrowDown" || (e.ctrlKey && latinKey(e) == "n");
      var up = e.key == "ArrowUp" || (e.ctrlKey && latinKey(e) == "p");
      if (down || up) {
        e.preventDefault();
        selectGoto(gotoAt + (down ? 1 : -1));
      } else if (e.key == "Enter") {
        e.preventDefault();
        var a = gotoList.children[gotoAt] && gotoList.children[gotoAt].firstChild;
        if (a) a.click();
      }
    });
    gotoList.addEventListener("pointermove", function (e) {
      var li = e.target.closest("li");
      if (li) selectGoto(Array.prototype.indexOf.call(gotoList.children, li));
    });
    // before the link is followed: its page shown, the box closed
    gotoList.addEventListener("click", function (e) {
      var a = e.target.closest("a");
      if (!a) return;
      var node = nodeOf.get(targetOf(a));
      if (node && node.state === "hidden") setQuery("");
      gotoBox.close();
      document.body.classList.remove("nav-open");
    }, true);
  }

  function openGoto() {
    if (!gotoInput) return;
    if (gotoBox.open) return gotoBox.close();
    closeBoxes();
    if (!gotoItems) {
      gotoItems = nodes.map(function (n) {
        var path = n.info ? n.info.path : crumbOf(n.h);
        return { node: n, title: titleOf(n.h), aliases: (n.h.dataset.aliases || "").toLowerCase(),
                 path: path.toLowerCase() };
      });
    }
    gotoInput.value = "";
    listGoto("");
    openBox(gotoBox);
  }

  function listGoto(q) {
    var terms = q.toLowerCase().split(/\s+/).filter(Boolean);
    var found = [];
    gotoItems.forEach(function (item, i) {
      var res = terms.length ? scoreGoto(item, terms) : { score: 0, at: [] };
      if (res) found.push({ item: item, score: res.score, at: res.at, i: i });
    });
    found.sort(function (a, b) { return b.score - a.score || a.i - b.i; });
    gotoList.textContent = "";
    found.slice(0, GOTO_MAX).forEach(function (f) {
      var h = f.item.node.h, li = gotoList.appendChild(el("li")), crumb = crumbOf(h);
      li.setAttribute("role", "option");
      var a = li.appendChild(linkTo(h.id));
      a.tabIndex = -1;
      markLetters(a.appendChild(el("span", "title")), f.item.title, f.at);
      if (crumb) a.appendChild(el("span", "crumb", crumb));
      if (f.item.node.state === "hidden") a.classList.add("off");
    });
    if (!found.length) gotoList.appendChild(el("li", "none", "no page has these letters in order"));
    selectGoto(0);
  }

  function selectGoto(i) {
    var items = gotoList.querySelectorAll("li[role=option]");
    if (!items.length) return;
    gotoAt = Math.max(0, Math.min(items.length - 1, i));
    items.forEach(function (li, j) { li.setAttribute("aria-selected", j === gotoAt ? "true" : "false"); });
    items[gotoAt].scrollIntoView({ block: "nearest" });
  }

  // every term in the title, an alias or the path, the best place for each; title letters to mark
  var GOTO_WEIGHTS = { title: 1, aliases: 0.8, path: 0.5 };
  function scoreGoto(item, terms) {
    var total = 0, at = [], inTitle = true;
    var title = item.title.toLowerCase();
    for (var t = 0; t < terms.length; t++) {
      var best = null, where = null;
      ["title", "aliases", "path"].forEach(function (field) {
        var m = fuzzy(terms[t], field === "title" ? title : item[field]);
        if (m && (!best || m.score * GOTO_WEIGHTS[field] > best.score)) {
          best = { score: m.score * GOTO_WEIGHTS[field], at: m.at };
          where = field;
        }
      });
      if (!best) return null;
      total += best.score;
      if (where === "title") at = at.concat(best.at);
      else inTitle = false;
    }
    return { score: total + (inTitle ? 40 : 0) - title.length / 10, at: at };
  }

  // term in s: whole, else its letters in order; score and where the letters are
  var WORD_START = /[\s\-_/.,:()[\]'"›]/;
  function fuzzy(term, s) {
    var i = s.indexOf(term);
    if (i >= 0) {
      var at = [];
      for (var k = 0; k < term.length; k++) at.push(i + k);
      var start = i === 0 || WORD_START.test(s[i - 1]);
      return { score: 100 + 12 * term.length + (i === 0 ? 40 : start ? 25 : 0) + (term === s ? 60 : 0), at: at };
    }
    return letters(term, s, true) || letters(term, s, false);
  }

  // letters in order, preferring for each one right after the last or at a start of a word,
  // which can skip past letters the rest needs, so then the earliest ones
  function letters(term, s, prefer) {
    var res = [], score = 0, from = 0;
    for (var j = 0; j < term.length; j++) {
      var c = term[j], pos = -1;
      for (var p = from; p < s.length; p++) {
        if (s[p] !== c) continue;
        if (pos < 0) pos = p;
        if (!prefer) break;
        if (p === res[res.length - 1] + 1 || p === 0 || WORD_START.test(s[p - 1])) {
          pos = p;
          break;
        }
      }
      if (pos < 0) return null;
      var after = res.length && pos === res[res.length - 1] + 1;
      score += 4 + (after ? 8 : 0) + (pos === 0 || WORD_START.test(s[pos - 1]) ? 7 : 0);
      res.push(pos);
      from = pos + 1;
    }
    return { score: score - (res[res.length - 1] - res[0] + 1 - term.length) / 2, at: res };
  }

  // text into title, runs of its letters at the places in <b>
  function markLetters(title, text, at) {
    var set = new Set(at), from = 0;
    for (var i = 1; i <= text.length; i++) {
      if (i < text.length && set.has(i) === set.has(from)) continue;
      title.append(set.has(from) ? el("b", "", text.slice(from, i)) : text.slice(from, i));
      from = i;
    }
  }

  // the key as a US layout has it where the layout types no Latin there, as a Cyrillic one does: shortcuts
  // go by what a key types in Latin layouts, Dvorak too, else by the key; Cyrillic layouts type . on the / key
  var CODE_KEYS = { BracketLeft: "[{", BracketRight: "]}", Slash: "/?", Comma: ",<", Period: ".>",
                    Semicolon: ";:", Quote: "'\"", Backquote: "`~", Minus: "-_", Equal: "=+" };
  function latinKey(e) {
    var key = e.key || "";
    var byCode = key.length === 1 && !/[ -~]/.test(key) || e.code === "Slash" && (key === "." || key === ",");
    if (!byCode) return key;
    var letter = /^Key([A-Z])$/.exec(e.code || ""), pair = CODE_KEYS[e.code];
    if (letter) return e.shiftKey ? letter[1] : letter[1].toLowerCase();
    return pair ? pair[e.shiftKey ? 1 : 0] : key;
  }

  // keys, not while typing nor with Ctrl, Alt or Meta: what one does, false when it does nothing
  var KEYS = {
    "+": function () { zoom(1, 0); },
    "-": function () { zoom(-1, 0); },
    "<": function () { zoom(0, -1); },
    ">": function () { zoom(0, 1); },
    "0": function () { zoom(0, 0); }
  };
  KEYS["="] = KEYS["+"];
  KEYS[","] = KEYS["<"];
  KEYS["."] = KEYS[">"];

  // not under a box: j and k go to the next and previous page, t to the top, [ and ] fold and unfold the tree,
  // u up to the page the logo links to, when built with --up, x clears the search
  var PAGE_KEYS = {
    j: function () { pageStep(1); },
    k: function () { pageStep(-1); },
    t: function () { window.scrollTo(0, 0); },
    "[": function () { foldAll(true); },
    "]": function () { foldAll(false); },
    u: function () {
      var up = document.getElementById("up");
      if (!up) return false;
      location.href = up.href;
    },
    x: function () {
      if (!query.value) return false;
      setQuery("");
    }
  };

  function bindKeys() {
    document.addEventListener("keydown", function (e) {
      var key = latinKey(e), act = null;
      var typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName);
      if (key == "k" && (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey) act = openGoto;
      else if (key == "/" && !typing) act = openSearch;
      else if (!typing && !e.ctrlKey && !e.metaKey && !e.altKey) {
        act = KEYS[key] || !document.querySelector("dialog.box[open]") && PAGE_KEYS[key];
      }
      if (act && act() !== false) e.preventDefault();
    });
  }

  function openSearch() {
    closeBoxes();
    document.body.classList.add("nav-open");
    query.focus();
    query.select();
  }

  // from the page being read, as spy finds it; back from inside a page goes to its start first
  function pageStep(dir) {
    var list = shownPages, cur = pageAt(READ_LINE);
    var i = dir > 0 ? cur + 1 : cur >= 0 && topOf(list[cur]) < -8 ? cur : cur - 1;
    if (i < 0) window.scrollTo(0, 0);
    else if (i < list.length) jumpTo(list[i]);
  }

  function showBuilt(time) {
    var at = new Date(time.getAttribute("datetime"));
    if (isNaN(at)) return;
    var pad = function (n) { return (n < 10 ? "0" : "") + n; };
    var text = at.getFullYear() + "-" + pad(at.getMonth() + 1) + "-" + pad(at.getDate()) + " " + pad(at.getHours()) + ":" + pad(at.getMinutes());
    time.textContent = text + " (" + ago((Date.now() - at) / 1000) + ")";
    time.title = at.toString();
  }

  // seconds as the largest whole unit, "3 hours ago"
  function ago(s) {
    if (s < 60) return "just now";
    var units = [["year", 31557600], ["month", 2629800], ["week", 604800], ["day", 86400], ["hour", 3600], ["minute", 60]];
    for (var i = 0; i < units.length; i++) {
      var n = Math.floor(s / units[i][1]);
      if (n >= 1) return n + " " + units[i][0] + (n > 1 ? "s" : "") + " ago";
    }
  }

  // events

  function bindEvents() {
    var ticking = false;
    var schedule = function () {
      if (ticking) return;
      ticking = true;
      requestAnimationFrame(function () {
        ticking = false;
        spy();
      });
    };
    window.addEventListener("scroll", schedule, { passive: true });
    // capture, so the header is measured or a page header unstuck before the browser jumps to the link target
    document.addEventListener("click", function (e) {
      var a = e.target.closest && e.target.closest('a[href^="#"]');
      if (!a) return;
      var id = hashId(a.getAttribute("href"));
      clearHead(id);
      unstick(id);
    }, true);
    // pages drawn as they near the window get their real size, moving the pages after them without a scroll
    if ("ResizeObserver" in window) {
      var resized = new ResizeObserver(schedule);
      content.querySelectorAll(":scope > section").forEach(function (box) { resized.observe(box); });
    }

    query.addEventListener("input", update);
    document.getElementById("clear").addEventListener("click", function () {
      setQuery("");
      query.focus();
    });
    query.addEventListener("keydown", function (e) {
      if (e.key == "Enter") {
        e.preventDefault();
        step(e.shiftKey ? -1 : 1);
        document.body.classList.remove("nav-open");
      } else if (e.key == "Escape") {
        e.preventDefault();
        escape();
      }
    });

    fold.addEventListener("click", foldAll);
    problems.addEventListener("click", function () { toggleTerm("is", "problem", isProblemTerm); });

    document.getElementById("menu").addEventListener("click", function () {
      document.body.classList.toggle("nav-open");
    });
    sidebar.addEventListener("click", function (e) {
      if (e.target.closest("#toc a, #home")) document.body.classList.remove("nav-open");
    });
  }

  // after all declarations above, constants among them
  fillAssets();
  bindResize();
  bindZoom();
  bindHelp();
  bindKeys();
  bindGoto();
  sizePages();
  floatAsides();
  markBoxDrawing();
  readNodes();
  buildTree(toc, tocItems(), tocEntry, updateFold);
  showSizes();
  buildFacets();
  bindEvents();
  if (location.hash) clearHead(hashId(location.hash));
  bindPreviews();
  bindItems();
  bindCode();
  restoreQuery();
  bindPlace();
  spy();
  // search index and links to pages, built when the page is idle so the first search and filter are quick
  if ("requestIdleCallback" in window) {
    requestIdleCallback(function () { if (!sections) buildIndex(); }, { timeout: 3000 });
    requestIdleCallback(function () { refsOf(null); }, { timeout: 3000 });
  }
})();
