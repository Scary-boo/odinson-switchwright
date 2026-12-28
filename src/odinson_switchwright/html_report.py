"""Self-contained HTML view of a review: each quote highlighted in the file it came from."""
from __future__ import annotations

from html import escape

_STYLE = """body{font:15px/1.5 system-ui,sans-serif;max-width:980px;margin:2em auto;padding:0 1em;color:#1b1f24;background:#fff}
h1{margin-bottom:.2em}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f6f8fa;padding:.8em;border-radius:6px}
table{border-collapse:collapse;width:100%}td,th{border:1px solid #d0d7de;padding:.4em .6em;text-align:left;vertical-align:top}
.ok{color:#116329;font-weight:600}.bad{color:#a40e26;font-weight:600}.src{font:13px/1.5 ui-monospace,monospace}
.src div{display:flex;gap:1em;white-space:pre-wrap;overflow-wrap:anywhere}.src b{color:#8c959f;font-weight:400;min-width:3em;text-align:right}
.src .hit{background:#fff1a8}"""


def find_lines(text, quote):
    """1-based numbers of every line touched by an exact occurrence of quote."""
    text = text.replace("\r\n", "\n")
    hits, start = set(), text.find(quote) if quote else -1
    while start >= 0:
        first = text.count("\n", 0, start) + 1
        hits.update(range(first, first + quote.count("\n") + 1))
        start = text.find(quote, start + 1)
    return sorted(hits)


def render(question, sources, steps, verdict, review, notices, final, rows, limitation, redact):
    def e(text):
        return escape(redact(text))

    out = ["<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">",
           "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">",
           "<title>Evidence review</title>", f"<style>{_STYLE}</style></head><body>", "<h1>Evidence review</h1>",
           f"<p>{e(question)}</p>"]
    good = sum(status == "VERIFIED" for _, _, status in rows)
    out.append(f"<p class=\"{'ok' if rows and good == len(rows) else 'bad'}\">{good} of {len(rows)} quotes found "
               f"in the approved files. Reviewer verdict: {e(verdict)}.</p><p>{e(limitation)}</p>")
    out += [f"<p class=\"bad\">{e(n)}</p>" for n in notices]
    out.append("<h2>Answer</h2><pre>" + e(final) + "</pre><h2>Quotes</h2><table><tr><th>File</th><th>Quote</th><th>Check</th></tr>")
    marked = {name: set() for name in sources}
    for name, quote, status in rows:
        where = find_lines(sources[name], quote) if status == "VERIFIED" else []
        if where:
            marked[name].update(where)
        cell = f"<a href=\"#{e(name)}-{where[0]}\">line {where[0]}</a>" if where else ""
        out.append(f"<tr><td>{e(name)}</td><td>{e(quote)}</td><td class=\"{'ok' if where else 'bad'}\">{e(status)} {cell}</td></tr>")
    out.append("</table><h2>Who did what</h2><ul>" + "".join(f"<li>{e(s)}</li>" for s in steps) + "</ul>")
    out.append("<h2>Reviewer</h2><pre>" + e(review) + "</pre><h2>Source files</h2>")
    for name, text in sources.items():
        out.append(f"<h3>{e(name)}</h3><div class=\"src\">")
        for n, line in enumerate(text.replace("\r\n", "\n").rstrip("\n").split("\n"), 1):
            hit = " class=\"hit\"" if n in marked[name] else ""
            out.append(f"<div id=\"{e(name)}-{n}\"{hit}><b>{n}</b><span>{e(line)}</span></div>")
        out.append("</div>")
    return "\n".join(out) + "</body></html>\n"
