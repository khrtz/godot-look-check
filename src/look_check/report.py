"""result.json, report.html, report.md and summary.md (for a PR comment / job summary) of a run."""
from __future__ import annotations

import html
import json
import math
import os
from typing import Dict, List, Optional

from .config import Config
from .pipeline import RunResult, ShotResult

ACCENT = "#1859d1"
FAIL = "#c62828"
KEY = ["luma.mean", "luma.p05", "luma.p95", "exposure.ev", "clip.high", "blocks.dark", "contrast.rms",
       "contrast.local", "color.saturation", "white.cct_grayworld", "white.cast", "sharpness.laplacian_var"]


def _f(v: Optional[float], nd: int = 3) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "–"
    if abs(v) >= 1000:
        return f"{v:.0f}"
    return f"{v:.{nd}f}"


def write_reports(res: RunResult, cfg: Config) -> Dict[str, str]:
    d = res.run_dir
    paths = {k: os.path.join(d, n) for k, n in (("json", "result.json"), ("html", "report.html"),
                                                ("md", "report.md"), ("summary", "summary.md"))}
    with open(paths["json"], "w", encoding="utf-8", newline="\n") as f:
        json.dump(res.to_dict(), f, indent=2)
    with open(paths["html"], "w", encoding="utf-8", newline="\n") as f:
        f.write(html_report(res, cfg))
    with open(paths["md"], "w", encoding="utf-8", newline="\n") as f:
        f.write(markdown_report(res, cfg))
    with open(paths["summary"], "w", encoding="utf-8", newline="\n") as f:
        f.write(summary_markdown(res, cfg))
    return paths


# --- histogram -----------------------------------------------------------------------------------

def histogram_svg(s: ShotResult, cfg: Config, w: int = 380, h: int = 140) -> str:
    hist = s.histogram or []
    if not hist:
        return ""
    pad_l, pad_b, pad_t = 8, 22, 20
    iw, ih = w - 2 * pad_l, h - pad_b - pad_t
    top = max(hist) or 1.0
    bw = iw / len(hist)
    parts = [f'<svg class="hist" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" '
             f'aria-label="luma histogram">']
    rule = next((r for r in cfg.shot(s.name).targets if r.metric == "luma.mean"), None)
    if rule is not None:
        lo = rule.min if rule.min is not None else 0.0
        hi = rule.max if rule.max is not None else 1.0
        parts.append(f'<rect x="{pad_l + lo * iw:.1f}" y="{pad_t}" width="{(hi - lo) * iw:.1f}" height="{ih}" '
                     f'fill="{ACCENT}" fill-opacity="0.12"/>')
        parts.append(f'<text x="{pad_l + (lo + hi) / 2 * iw:.1f}" y="{pad_t - 6}" class="band" '
                     f'text-anchor="middle">target mean {lo:g}–{hi:g}</text>')
    for i, v in enumerate(hist):
        bh = ih * v / top
        parts.append(f'<rect x="{pad_l + i * bw:.1f}" y="{pad_t + ih - bh:.1f}" width="{max(bw - 0.6, 0.4):.1f}" '
                     f'height="{bh:.1f}" fill="#8a8f98"/>')
    bm = s.baseline.get("values", {}).get("delta.luma.mean") if s.baseline else None
    mean = s.metrics.get("luma.mean")
    if mean is not None and bm is not None:
        x = pad_l + (mean - bm) * iw
        parts.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{pad_t}" y2="{pad_t + ih}" stroke="#444" '
                     f'stroke-dasharray="3 2" stroke-width="1.2"/>')
    if mean is not None:
        x = pad_l + mean * iw
        col = FAIL if rule is not None and ((rule.min is not None and mean < rule.min) or
                                            (rule.max is not None and mean > rule.max)) else ACCENT
        parts.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{pad_t}" y2="{pad_t + ih}" stroke="{col}" stroke-width="2"/>')
    for t in (0.0, 0.25, 0.5, 0.75, 1.0):
        x = pad_l + t * iw
        parts.append(f'<text x="{x:.1f}" y="{h - 6}" class="ax" text-anchor="middle">{t:g}</text>')
    parts.append(f'<line x1="{pad_l}" x2="{pad_l + iw}" y1="{pad_t + ih}" y2="{pad_t + ih}" stroke="#bbb"/>')
    parts.append("</svg>")
    return "".join(parts)


# --- HTML ----------------------------------------------------------------------------------------

CSS = f"""
*{{box-sizing:border-box}}
body{{margin:0;background:#fff;color:#1d1f23;font:14px/1.45 "Segoe UI","Noto Sans JP","Helvetica Neue",Arial,sans-serif}}
header{{padding:14px 20px 10px;border-bottom:3px solid {ACCENT}}}
h1{{font-size:20px;margin:0 0 4px;font-weight:700}}
.env{{color:#555;font-size:12.5px}}
.env b{{color:#1d1f23;font-weight:600}}
.counts{{display:flex;gap:18px;margin-top:8px;font-weight:700;font-size:15px}}
.counts .fail{{color:{FAIL}}} .counts .pass{{color:{ACCENT}}}
section.shot{{padding:12px 20px 16px;border-bottom:1px solid #dcdfe4}}
.shot h2{{font-size:16px;margin:0 0 8px;display:flex;align-items:center;gap:10px}}
.tag{{font-size:12px;font-weight:700;padding:1px 7px;color:#fff;background:{ACCENT};letter-spacing:.04em}}
.tag.fail,.tag.error{{background:{FAIL}}}
.imgs{{display:grid;grid-template-columns:repeat(var(--n),1fr);gap:6px}}
.imgs figure{{margin:0}}
.imgs img{{width:100%;display:block;border:1px solid #d0d3d8}}
.imgs figcaption{{font-size:12px;color:#555;margin-top:2px}}
.cols{{display:grid;grid-template-columns:minmax(0,1.5fr) minmax(0,1fr);gap:18px;margin-top:10px}}
table{{border-collapse:collapse;width:100%;font-size:13px}}
th,td{{text-align:left;padding:3px 6px;border-bottom:1px solid #e6e8eb;vertical-align:top}}
td:first-child{{white-space:nowrap}}
th{{color:#555;font-weight:600;font-size:12px}}
td.num{{font-variant-numeric:tabular-nums;text-align:right;white-space:nowrap}}
tr.bad td{{color:{FAIL};font-weight:600}}
tr.bad td.hint{{font-weight:400;color:#7a2020}}
.ok{{color:{ACCENT};font-weight:700}} .ng{{color:{FAIL};font-weight:700}}
.hist .band{{font-size:11px;fill:{ACCENT}}} .hist .ax{{font-size:11px;fill:#666}}
.warn{{color:#8a5a00;font-size:12.5px;margin:6px 0 0}}
.kv td:first-child{{color:#555}}
"""


def _img(src: Optional[str], cap: str) -> str:
    if not src:
        return f'<figure><div style="aspect-ratio:16/9;border:1px dashed #c4c8ce;display:flex;align-items:center;' \
               f'justify-content:center;color:#888;font-size:12px">none</div><figcaption>{html.escape(cap)}</figcaption></figure>'
    return f'<figure><a href="{html.escape(src)}"><img src="{html.escape(src)}" alt="{html.escape(cap)}"></a>' \
           f'<figcaption>{html.escape(cap)}</figcaption></figure>'


def _shot_html(s: ShotResult, cfg: Config) -> str:
    out = [f'<section class="shot" id="{html.escape(s.name)}"><h2>{html.escape(s.name)}'
           f'<span class="tag {s.status}">{s.status.upper()}</span></h2>']
    if s.status == "error":
        out.append(f'<p class="ng">capture failed: {html.escape(str(s.capture.get("error", "")))}</p>')
        tail = "\n".join(s.capture.get("log_tail", [])[-8:])
        if tail:
            out.append(f"<pre style='font-size:12px;background:#f5f6f7;padding:6px'>{html.escape(tail)}</pre>")
        out.append("</section>")
        return "".join(out)
    imgs = []
    bst = s.baseline.get("status")
    approved = s.baseline.get("approved", {}) if bst == "compared" else {}
    when = ", ".join(x for x in (str(approved.get("updated_at") or "")[:10],
                                 str(approved.get("source_commit") or "")[:8]) if x)
    bcap = "approved baseline" + (f" ({when})" if when else "") if approved else "baseline (none yet)"
    imgs.append(_img(s.files.get("baseline"), bcap))
    imgs.append(_img(s.files.get("current"), "this run"))
    if bst == "compared":
        v = s.baseline["values"]
        imgs.append(_img(s.files.get("diff"), f"difference (CIEDE2000, 0–{cfg.compare_params.heat_max_de:g})  "
                                               f"SSIM {_f(v.get('ssim'), 4)}"))
    if s.files.get("reference"):
        imgs.append(_img(s.files.get("reference"), "reference"))
    out.append(f'<div class="imgs" style="--n:{len(imgs)}">{"".join(imgs)}</div>')
    out.append('<div class="cols"><div><table><tr><th>rule</th><th></th><th>value</th><th>expected</th><th>hint</th></tr>')
    for c in s.checks:
        cls = "" if c.ok else ' class="bad"'
        mark = '<span class="ok">ok</span>' if c.ok else '<span class="ng">✕</span>'
        out.append(f"<tr{cls}><td>{html.escape(c.section)}: {html.escape(c.metric)}</td><td>{mark}</td>"
                   f'<td class="num">{_f(c.value, 4)}</td><td>{html.escape(c.expected)}</td>'
                   f'<td class="hint">{html.escape(c.hint)}</td></tr>')
    out.append("</table>")
    for w in s.warnings:
        out.append(f'<p class="warn">{html.escape(w)}</p>')
    out.append("</div><div>")
    out.append(histogram_svg(s, cfg))
    out.append('<table class="kv">')
    for k in KEY:
        if k in s.metrics:
            dv = s.baseline.get("values", {}).get("delta." + k) if bst == "compared" else None
            d = f' <span style="color:#777">({dv:+.3g})</span>' if dv is not None and abs(dv) > 1e-9 else ""
            out.append(f'<tr><td>{k}</td><td class="num">{_f(s.metrics[k])}{d}</td></tr>')
    out.append("</table></div></div></section>")
    return "".join(out)


def html_report(res: RunResult, cfg: Config) -> str:
    e = res.environment
    c = res.counts
    g = e.get("git", {})
    commit = (str(g.get("commit") or "")[:8] + (" (dirty)" if g.get("dirty") else "")) or "–"
    env = (f'<b>{html.escape(os.path.basename(cfg.path))}</b> · profile <b>{html.escape(res.profile)}</b> · '
           f'Godot <b>{html.escape(e.get("godot", ""))}</b> · {html.escape(e.get("rendering_driver", ""))} · '
           f'{html.escape(e.get("adapter", ""))} · {cfg.capture.width}×{cfg.capture.height}, '
           f'{cfg.capture.frames} frames at {cfg.capture.fps} fps, seed {cfg.capture.seed} · commit {html.escape(commit)}')
    verdict = "PASS" if res.ok else ("ERROR" if c["error"] else "FAIL")
    head = (f"<header><h1>look-check · {verdict}</h1><div class='env'>{env}</div>"
            f"<div class='counts'><span class='pass'>{c['pass']} pass</span>"
            f"<span class='fail'>{c['fail']} fail</span><span class='fail'>{c['error']} error</span></div></header>")
    body = "".join(_shot_html(s, cfg) for s in res.shots)
    return (f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>look-check {verdict} – "
            f"{html.escape(res.run_id)}</title><style>{CSS}</style></head><body>{head}{body}</body></html>\n")


# --- Markdown ------------------------------------------------------------------------------------

def _first_fail(s: ShotResult) -> str:
    if s.status == "error":
        return "capture failed: " + str(s.capture.get("error", ""))
    f = s.failed
    return f[0].message + (f" (+{len(f) - 1} more)" if len(f) > 1 else "") if f else ""


def summary_markdown(res: RunResult, cfg: Config, artifact_url: str = "") -> str:
    c = res.counts
    e = res.environment
    icon = {"pass": "pass", "fail": "**FAIL**", "error": "**ERROR**"}
    lines = ["<!-- look-check -->",
             f"### look-check: {'pass' if res.ok else 'FAIL'} — {c['pass']} pass, {c['fail']} fail, {c['error']} error",
             "",
             f"profile `{res.profile}` · Godot {e.get('godot', '')} · {e.get('adapter', '')} · "
             f"{cfg.capture.width}x{cfg.capture.height}, {cfg.capture.frames} frames at {cfg.capture.fps} fps",
             "",
             "| shot | result | luma mean | SSIM vs baseline | ΔE00 p95 | first failure |",
             "| --- | --- | ---: | ---: | ---: | --- |"]
    for s in res.shots:
        bv = s.baseline.get("values", {}) if s.baseline.get("status") == "compared" else {}
        ssim = _f(bv.get("ssim"), 4) if bv else ("new" if s.baseline.get("status") == "missing" else "–")
        lines.append(f"| {s.name} | {icon[s.status]} | {_f(s.metrics.get('luma.mean'))} | {ssim} | "
                     f"{_f(bv.get('delta_e.p95'), 2) if bv else '–'} | {_first_fail(s).replace('|', '/')} |")
    steps = res.next_steps()
    if steps:
        lines += ["", "<details><summary>what to change</summary>", ""] + [f"- {x}" for x in steps] + ["", "</details>"]
    if artifact_url:
        lines += ["", f"Images, diff heatmaps and the HTML report: [artifact]({artifact_url})"]
    return "\n".join(lines) + "\n"


def markdown_report(res: RunResult, cfg: Config) -> str:
    out = [summary_markdown(res, cfg).replace("<!-- look-check -->\n", "")]
    for s in res.shots:
        out.append(f"\n## {s.name}: {s.status}\n")
        if s.status == "error":
            out.append(f"capture failed: {s.capture.get('error', '')}\n")
            continue
        imgs = [(s.files.get(k), k) for k in ("baseline", "current", "diff", "reference") if s.files.get(k)]
        if imgs:
            out.append("| " + " | ".join(k for _, k in imgs) + " |\n| " + " | ".join("---" for _ in imgs) + " |\n| "
                       + " | ".join(f"![{k}]({p})" for p, k in imgs) + " |\n")
        out.append("\n| rule | value | expected | |\n| --- | ---: | --- | --- |\n")
        for c in s.checks:
            out.append(f"| {c.section}: `{c.metric}` | {_f(c.value, 4)} | {c.expected} | "
                       f"{'ok' if c.ok else '**fail** — ' + c.hint} |\n")
        for w in s.warnings:
            out.append(f"\n> {w}\n")
    return "".join(out)
