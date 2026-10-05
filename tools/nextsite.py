"""Правка готовой статической сборки Next.js 14 (app router, output: export).

Каждая страница хранит содержимое в трёх местах:
  * HTML-разметка в index.html (то, что видит браузер до загрузки JS);
  * RSC payload, встроенный в index.html скриптами self.__next_f.push([1, "..."])
    (по нему React «оживляет» страницу — гидратация);
  * index.txt — тот же payload для переходов по сайту без перезагрузки
    (номера строк-ссылок в нём другие, чем во встроенном).

Если разметка и payload расходятся по тексту или структуре, React выдаёт ошибку
гидратации и перерисовывает страницу. Поэтому любые правки делаются во всех трёх
местах сразу, а результат проверяется tools/check.mjs в Chromium.
"""

import html as _html
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ---------------------------------------------------------------- payload


class Payload:
    """RSC payload: последовательность строк `id:значение`."""

    def __init__(self, text):
        self.rows = []  # [id, kind, value]; kind: 'json' | 'T' | prefix like 'I', 'HL'
        b = text.encode("utf-8")
        i = 0
        while i < len(b):
            colon = b.index(b":", i)
            rid = b[i:colon].decode()
            j = colon + 1
            if b[j : j + 1] == b"T":
                comma = b.index(b",", j)
                n = int(b[j + 1 : comma], 16)
                val = b[comma + 1 : comma + 1 + n].decode("utf-8")
                self.rows.append([rid, "T", val])
                i = comma + 1 + n
                continue
            nl = b.index(b"\n", j)
            raw = b[j:nl].decode("utf-8")
            m = re.match(r"^([A-Z]*)(.*)$", raw, re.S)
            prefix, rest = m.group(1), m.group(2)
            self.rows.append([rid, prefix or "json", json.loads(rest)])
            i = nl + 1

    def dump(self):
        out = []
        for rid, kind, val in self.rows:
            if kind == "T":
                out.append(f"{rid}:T{len(val.encode('utf-8')):x},{val}")
            else:
                pre = "" if kind == "json" else kind
                out.append(f"{rid}:{pre}{jdump(val)}\n")
        return "".join(out)

    def row(self, rid):
        for r in self.rows:
            if r[0] == rid:
                return r
        raise KeyError(rid)

    def ref(self, module_id, export=""):
        """'$L<id>' для клиентского компонента (строка I[module, chunks, export])."""
        for rid, kind, val in self.rows:
            if kind == "I" and str(val[0]) == str(module_id) and val[2] == export:
                return "$L" + rid
        return None

    def add_import(self, like_module, like_export, module_id, export):
        """Добавить строку I[...] для компонента, которого ещё нет в payload."""
        ex = self.ref(module_id, export)
        if ex:
            return ex
        src = self.row(self.ref(like_module, like_export)[2:])
        new_id = self.free_id()
        self.rows.insert(self.rows.index(src) + 1, [new_id, "I", [module_id, src[2][1], export]])
        return "$L" + new_id

    def free_id(self):
        used = {r[0] for r in self.rows}
        n = 1
        while format(n, "x") in used:
            n += 1
        return format(n, "x")

    def seed(self):
        """Корень дерева страницы (initialSeedData / flight data)."""
        r0 = self.row("0")[2]
        if isinstance(r0, list) and r0[:1] == ["$"]:  # встроенный в HTML
            return r0[3]["initialSeedData"]
        return r0[1][0][1]  # index.txt: [buildId, [[tree, seed, head]]]

    def find(self, pred):
        """(node, parent, key) для всех элементов во всех строках, где pred(node)."""
        res = []
        for r in self.rows:
            if r[1] == "json":
                res += find_els(r[2], pred)
        return res

    def remove(self, pred, count=1):
        found = self.find(pred)
        if count is not None and len(found) != count:
            raise AssertionError(f"remove: найдено {len(found)}, ожидалось {count}")
        for node, parent, key in found:
            if isinstance(parent, list) and not is_el(parent):
                parent.remove(node)
            else:
                parent[key] = None
        return len(found)

    def head_rows(self):
        """Строки с метаданными (<title>, <meta>…)."""
        res = []
        for rid, kind, val in self.rows:
            if kind == "json" and isinstance(val, list) and val and isinstance(val[0], list) and val[0][:2] == ["$", "meta"]:
                res.append(val)
        return res


def jdump(v):
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


# ---------------------------------------------------------------- tree helpers


def is_el(n):
    return isinstance(n, list) and len(n) == 4 and n[0] == "$" and isinstance(n[1], str) and isinstance(n[3], dict)


def walk(node, fn, parent=None, key=None):
    """Обход всех узлов; fn(node, parent, key)."""
    fn(node, parent, key)
    if isinstance(node, list):
        for i, c in enumerate(list(node)):
            walk(c, fn, node, i)
    elif isinstance(node, dict):
        for k, c in list(node.items()):
            walk(c, fn, node, k)


def map_strings(node, fn):
    if isinstance(node, str):
        return fn(node)
    if isinstance(node, list):
        return [map_strings(c, fn) for c in node]
    if isinstance(node, dict):
        return {k: map_strings(v, fn) for k, v in node.items()}
    return node


def text_of(node):
    parts = []

    def f(n, p, k):
        if isinstance(n, str) and isinstance(p, dict) and k == "children":
            parts.append(n)
        elif isinstance(n, str) and isinstance(p, list) and not (is_el(p) and k < 3):
            parts.append(n)

    walk(node, f)
    return " ".join(x for x in parts if not x.startswith("$"))


def find_els(root, pred):
    """Список (node, parent, key) для элементов, удовлетворяющих pred(node)."""
    res = []

    def f(n, p, k):
        if is_el(n) and pred(n):
            res.append((n, p, k))

    walk(root, f)
    return res


def cls(n):
    return n[3].get("className", "") if is_el(n) else ""


# ---------------------------------------------------------------- markup helpers

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


def esc(s):
    """Экранирование как в React SSR."""
    return (
        s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("'", "&#x27;")
    )


def element_span(markup, start):
    """Границы элемента, открывающий тег которого начинается в позиции start."""
    m = re.match(r"<([a-zA-Z0-9]+)", markup[start:])
    tag = m.group(1)
    if tag in VOID:
        return start, markup.index(">", start) + 1
    depth = 0
    for t in re.finditer(r"<(/?)" + tag + r"(?=[\s>/])[^>]*>", markup[start:]):
        if t.group(1):
            depth -= 1
        elif not t.group(0).endswith("/>"):
            depth += 1
        if depth == 0:
            return start, start + t.end()
    raise ValueError("unbalanced " + tag)


# ---------------------------------------------------------------- HTML rendering of new RSC nodes

ATTR = {"className": "class", "htmlFor": "for", "httpEquiv": "http-equiv", "acceptCharset": "accept-charset"}
SVG_KEBAB = re.compile(r"^(stroke|fill|clip|font|text|marker|stop|flood|lighting|color|dominant|alignment|baseline|glyph"
                      r"|image|letter|overline|paint|pointer|shape|strikethrough|underline|unicode|vector|word|writing)[A-Z]")
BOOL = {"hidden", "open", "disabled", "checked", "async", "defer", "required", "readonly", "multiple", "selected"}


def style_str(d):
    out = []
    for k, v in d.items():
        k2 = re.sub(r"([A-Z])", lambda m: "-" + m.group(1).lower(), k)
        out.append(f"{k2}:{v}")
    return ";".join(out)


def render(node, link_ref=None, icon_ref=None, payload=None, client=None):
    """RSC-узел -> HTML так, как его выдал бы React SSR.

    Поддерживаются обычные теги, next/link (link_ref) и иконки lucide (icon_ref);
    payload нужен, чтобы раскрыть ссылки вида "$9" на данные иконки;
    client — {'$L..': fn(props) -> html} для остальных клиентских компонентов."""
    out = []

    def resolve(v):
        """Раскрыть ссылки "$<id>" на другие строки payload (рекурсивно)."""
        if isinstance(v, str) and re.fullmatch(r"\$[0-9a-f]+", v):
            return resolve(payload.row(v[1:])[2])
        if isinstance(v, list):
            return [resolve(x) for x in v]
        if isinstance(v, dict):
            return {k: resolve(x) for k, x in v.items()}
        return v

    def icon_svg(props):
        icon = resolve(props["icon"])
        attrs = {"xmlns": "http://www.w3.org/2000/svg", "width": "24", "height": "24", "viewBox": "0 0 24 24", "fill": "none",
                 "stroke": "currentColor", "stroke-width": "2", "stroke-linecap": "round", "stroke-linejoin": "round",
                 "class": " ".join(x for x in ["lucide", "lucide-" + icon["name"]]
                                  + ["lucide-" + a for a in icon.get("aliases") or []] + [props.get("className", "")] if x)}
        for k, v in props.items():
            if k in ("icon", "className", "children"):
                continue
            attrs[k] = style_str(v) if k == "style" else ("true" if v is True else str(v))
        s = "<svg" + "".join(f' {k}="{esc(v)}"' for k, v in attrs.items()) + ">"
        for tag, a in icon["node"]:
            s += "<" + tag + "".join(f' {k}="{esc(str(v))}"' for k, v in a.items() if k != "key") + f"></{tag}>"
        return s + "</svg>"

    def r(n):
        if n is None or n is False or n is True or n == "$undefined":
            return
        if isinstance(n, str):
            out.append(esc(n[1:] if n.startswith("$$") else n))
            return
        if isinstance(n, (int, float)):
            out.append(str(n))
            return
        if isinstance(n, list) and not is_el(n):
            prev_text = False
            for c in n:
                is_text = isinstance(c, (str, int, float)) and c != "$undefined" and not is_el(c)
                if is_text and prev_text:
                    out.append("<!-- -->")
                r(c)
                if c is None or c is False or c is True or c == "$undefined":
                    continue
                prev_text = is_text
            return
        tag, props = n[1], n[3]
        if icon_ref and tag == icon_ref:
            out.append(icon_svg(props))
            return
        if client and tag in client:
            out.append(client[tag](props))
            return
        if link_ref and tag == link_ref:
            tag = "a"
            props = dict(props)
            props.pop("prefetch", None)
            props.pop("scroll", None)
            href = props.pop("href")
            if href.startswith("/") and not href.endswith("/") and not re.search(r"[#?]|\.\w+$", href):
                href += "/"  # trailingSlash: true в next.config
            props["href"] = href
        elif tag.startswith("$"):
            raise ValueError("cannot render client component " + tag)
        attrs = []
        for k, v in props.items():
            if k in ("children", "dangerouslySetInnerHTML") or v is None or v == "$undefined":
                continue
            name = ATTR.get(k) or (re.sub(r"([A-Z])", lambda m: "-" + m.group(1).lower(), k) if SVG_KEBAB.match(k) else k)
            if k == "style":
                attrs.append(f' style="{esc(style_str(v))}"')
            elif v is True:
                attrs.append(f' {name}=""' if k in BOOL else f' {name}="true"')
            elif v is False:
                if k.startswith("aria-") or k.startswith("data-"):
                    attrs.append(f' {name}="false"')
            else:
                attrs.append(f' {name}="{esc(str(v))}"')
        out.append(f"<{tag}{''.join(attrs)}>")
        if tag in VOID:
            out[-1] = out[-1][:-1] + "/>"
            return
        if "dangerouslySetInnerHTML" in props:
            out.append(props["dangerouslySetInnerHTML"]["__html"])
        else:
            ch = props.get("children")
            r(ch if isinstance(ch, list) and not is_el(ch) else [ch])
        out.append(f"</{tag}>")

    r(node)
    return "".join(out)


def el(tag, props=None, *children):
    """Удобный конструктор RSC-узла: el('p', {'className': 'x'}, 'текст')."""
    props = dict(props or {})
    key = props.pop("key", None)
    if children:
        props["children"] = children[0] if len(children) == 1 else list(children)
    return ["$", tag, key, props]


# ---------------------------------------------------------------- page

PUSH_RE = re.compile(r'<script>self\.__next_f\.push\((\[1,".*?"\])\)</script>', re.S)


def html_escape_json(s):
    return s.replace("&", "\\u0026").replace(">", "\\u003e").replace("<", "\\u003c").replace(
        "\u2028", "\\u2028").replace("\u2029", "\\u2029")


class Page:
    def __init__(self, rel):
        """rel: 'kontakty', '' для главной, '404.html' для отдельного файла."""
        self.rel = rel
        if rel.endswith(".html"):
            self.html_path = os.path.join(ROOT, rel)
            self.txt_path = None
        else:
            d = os.path.join(ROOT, rel)
            self.html_path = os.path.join(d, "index.html")
            self.txt_path = os.path.join(d, "index.txt")
            if not os.path.exists(self.txt_path):
                self.txt_path = None
        src = open(self.html_path, encoding="utf-8").read()
        pushes = list(PUSH_RE.finditer(src))
        self.hp = Payload("".join(json.loads(m.group(1))[1] for m in pushes))
        # разметка без скриптов payload; маркер — место первого push
        first = pushes[0]
        self.markup = src[: first.start()] + "\x00PAYLOAD\x00" + PUSH_RE.sub("", src[first.end():])
        self.tp = Payload(open(self.txt_path, encoding="utf-8").read()) if self.txt_path else None

    @property
    def payloads(self):
        return [p for p in (self.hp, self.tp) if p is not None]

    # --- общие правки

    def replace_text(self, old, new, count=None, markup=True):
        """Заменить строку текста везде: в разметке и в обоих payload."""
        n_m = self.markup.count(esc(old)) if markup else 0
        if markup:
            self.markup = self.markup.replace(esc(old), esc(new))
        n_p = 0
        for p in self.payloads:
            c = [0]

            def f(s):
                if old in s:
                    c[0] += s.count(old)
                    return s.replace(old, new)
                return s

            for r in p.rows:
                if r[1] in ("json", "T"):
                    r[2] = f(r[2]) if r[1] == "T" else map_strings(r[2], f)
            n_p += c[0]
        if count is not None and (n_m, n_p) != count:
            raise AssertionError(f"{self.rel}: replace {old!r}: markup {n_m}, payload {n_p}, ожидалось {count}")
        return n_m, n_p

    def replace_markup(self, old, new, count=1):
        c = self.markup.count(old)
        if count is not None and c != count:
            raise AssertionError(f"{self.rel}: markup {old[:80]!r}: найдено {c}, ожидалось {count}")
        self.markup = self.markup.replace(old, new)

    def remove_markup_element(self, start_pattern, count=1):
        """Удалить из разметки элементы, чей открывающий тег совпадает с regex."""
        spans = []
        for m in re.finditer(start_pattern, self.markup):
            spans.append(element_span(self.markup, m.start()))
        if count is not None and len(spans) != count:
            raise AssertionError(f"{self.rel}: {start_pattern!r}: найдено {len(spans)}, ожидалось {count}")
        for a, b in reversed(spans):
            self.markup = self.markup[:a] + self.markup[b:]
        return len(spans)

    # (module, export) -> fn(props) -> html: SSR-разметка клиентских компонентов
    client = {}

    def refs(self, p):
        return {"link": p.ref(2972, ""), "icon": p.ref(5466, "default")}

    def render(self, node, p=None):
        p = p or self.hp
        r = self.refs(p)
        client = {}
        for (mod, export), fn in self.client.items():
            ref = p.ref(mod, export)
            if ref:
                client[ref] = fn
        return render(node, r["link"], r["icon"], p, client)

    # --- метаданные

    def set_meta(self, **kw):
        """title, description, keywords, canonical, og_url, og_image, og_type, published и т.п."""
        pairs = {
            "title": [("title", None)],
            "description": [("name", "description"), ("property", "og:description"), ("name", "twitter:description")],
            "keywords": [("name", "keywords")],
            "robots": [("name", "robots")],
            "url": [("link", "canonical"), ("property", "og:url")],
            "image": [("property", "og:image"), ("name", "twitter:image")],
            "image_alt": [("property", "og:image:alt")],
            "og_type": [("property", "og:type")],
            "published": [("property", "article:published_time")],
        }
        for key, value in kw.items():
            for kind, name in pairs[key]:
                if key == "title":
                    targets = [("title", None), ("property", "og:title"), ("name", "twitter:title")]
                else:
                    targets = [(kind, name)]
                for kind2, name2 in targets:
                    self._set_one(kind2, name2, value)

    def _set_one(self, kind, name, value):
        n_m = 0
        head_end = self.markup.index("</head>")
        head = self.markup[:head_end]
        if kind == "title":
            head, n_m = re.subn(r"<title>[^<]*</title>", "<title>" + esc(value) + "</title>", head)
        elif kind == "link":
            head, n_m = re.subn(r'<link rel="' + name + r'" href="[^"]*"/>', '<link rel="' + name + '" href="' + esc(value) + '"/>', head)
        else:
            head, n_m = re.subn(r'<meta ' + kind + '="' + re.escape(name) + r'" content="[^"]*"/>',
                                '<meta ' + kind + '="' + name + '" content="' + esc(value) + '"/>', head)
        self.markup = head + self.markup[head_end:]
        if n_m != 1:
            raise AssertionError(f"{self.rel}: meta {kind} {name}: {n_m}")
        for p in self.payloads:
            n_p = 0
            for row in p.head_rows():
                for el_ in row:
                    t, pr = el_[1], el_[3]
                    if kind == "title" and t == "title":
                        pr["children"] = value; n_p += 1
                    elif kind == "link" and t == "link" and pr.get("rel") == name:
                        pr["href"] = value; n_p += 1
                    elif kind in ("name", "property") and t == "meta" and pr.get(kind) == name:
                        pr["content"] = value; n_p += 1
            if n_p != 1:
                raise AssertionError(f"{self.rel}: payload meta {kind} {name}: {n_p}")

    def edit_node(self, pred, fn, count=1):
        """Заменить элемент(ы) во всех трёх местах.

        fn(копия узла, refs) возвращает новый узел, список узлов или None (удалить).
        refs — {'link': '$L..', 'icon': '$L..'} для конкретного payload. Разметка
        находится по точному рендеру старого узла, поэтому внутри узла допустимы
        только обычные теги, ссылки и иконки."""
        for p in self.payloads:
            found = p.find(pred)
            if count is not None and len(found) != count:
                raise AssertionError(f"{self.rel}: edit_node: найдено {len(found)}, ожидалось {count}")
            for node, parent, key in found:
                old_html = self.render(node, p) if p is self.hp else None
                new = fn(json.loads(json.dumps(node)), self.refs(p))
                news = [] if new is None else (new if isinstance(new, list) and not is_el(new) else [new])
                if isinstance(parent, list) and not is_el(parent):
                    i = next(i for i, c in enumerate(parent) if c is node)
                    parent[i:i + 1] = news
                else:
                    if len(news) > 1:
                        raise AssertionError("несколько узлов вместо одного children")
                    parent[key] = news[0] if news else None
                if p is self.hp:
                    if old_html not in self.markup:
                        raise AssertionError(f"{self.rel}: разметка узла не найдена: {old_html[:120]}")
                    self.markup = self.markup.replace(old_html, "".join(self.render(n) for n in news), 1)

    def tree_edit(self, fn):
        """fn(payload) вызывается для встроенного payload и для index.txt."""
        return [fn(p) for p in self.payloads]

    def save(self):
        payload = self.hp.dump()
        script = "<script>self.__next_f.push(" + html_escape_json(jdump([1, payload])) + ")</script>"
        out = self.markup.replace("\x00PAYLOAD\x00", script)
        open(self.html_path, "w", encoding="utf-8").write(out)
        if self.tp is not None:
            open(self.txt_path, "w", encoding="utf-8").write(self.tp.dump())


def all_pages():
    res = []
    for dirpath, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("_next", "tools", "server", "node_modules")]
        if "index.html" in files:
            res.append(os.path.relpath(dirpath, ROOT).replace(".", "", 1) if dirpath == ROOT else os.path.relpath(dirpath, ROOT))
    return sorted(res)


# ---------------------------------------------------------------- CSS

_CSS_CLASSES = None


def css_classes():
    """Все классы, которые есть в собранном CSS (Tailwind собирает только использованные)."""
    global _CSS_CLASSES
    if _CSS_CLASSES is None:
        import glob
        css = "".join(open(f, encoding="utf-8").read() for f in glob.glob(os.path.join(ROOT, "_next/static/css/*.css")))
        _CSS_CLASSES = {re.sub(r"\\(.)", r"\1", m.group(1)) for m in re.finditer(r"\.((?:\\.|[A-Za-z0-9_-])+)", css)}
    return _CSS_CLASSES


def missing_classes(node):
    """Классы из className узла (и потомков), которых нет в CSS сайта."""
    have = css_classes()
    miss = set()

    def f(n, p, k):
        if is_el(n):
            for c in (n[3].get("className") or "").split():
                if c not in have:
                    miss.add(c)

    walk(node, f)
    return miss
