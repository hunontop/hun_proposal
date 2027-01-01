# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Any, Iterable, Optional, Sequence

EMU_W_IN, EMU_H_IN = 13.333, 7.5


class Skin:

    def __init__(self, tokens: dict):
        self.tokens = tokens or {}


    def _colors(self) -> dict:
        return self.tokens.get("colors") or {}

    def pick(self, *keys: str, default: str = "404040") -> str:
        c = self._colors()
        for k in keys:
            if k in c:
                return str(c[k]).lstrip("#")
        return default

    @property
    def primary(self) -> str:
        return self.pick("navy", "dark_navy", "deep_navy", default="1F3864")

    @property
    def accent(self) -> str:
        return self.pick("orange", "orange_deep", "bright_blue", "orange_bright", default="2E5496")

    @property
    def ink(self) -> str:
        return self.pick("black", "text_dark", default="1A1A1A")

    @property
    def muted(self) -> str:
        return self.pick("gray_text", "footer_gray", default="808080")

    @property
    def flag(self) -> str:
        return self.pick("red", "section_concern", "status_red", default="C00000")

    @property
    def cover_bg(self) -> str:
        return self.pick("section_cover", "deep_navy", "navy", default="1F3864")

    @property
    def panel(self) -> str:
        return self.pick("panel_bg", "light_gray", "bg_gray", default="F2F2F2")

    @property
    def rule(self) -> str:
        return self.pick("rule_gray", "line_gray", default="D9D9D9")

    @property
    def white(self) -> str:
        return "FFFFFF"


    def family(self) -> str:
        return (self.tokens.get("fonts") or {}).get("family", "Arial")

    def fsize(self, key: str, default: int) -> int:
        return ((self.tokens.get("fonts") or {}).get("sizes") or {}).get(key, default)


    @staticmethod
    def rgb(hex_str: str):
        from pptx.dml.color import RGBColor
        return RGBColor.from_string(str(hex_str).lstrip("#"))


def blank_slide(prs):
    return prs.slides.add_slide(prs.slide_layouts[6])


def add_textbox(slide, left, top, width, height, *, anchor: str = "top"):
    from pptx.util import Inches, Emu
    from pptx.enum.text import MSO_ANCHOR
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = Emu(0); tf.margin_right = Emu(0)
    tf.margin_top = Emu(0); tf.margin_bottom = Emu(0)
    tf.vertical_anchor = {"top": MSO_ANCHOR.TOP, "middle": MSO_ANCHOR.MIDDLE,
                          "bottom": MSO_ANCHOR.BOTTOM}.get(anchor, MSO_ANCHOR.TOP)
    return tb


def _keep_words(p, run):
    p._p.get_or_add_pPr().set("latinLnBrk", "0")
    run._r.get_or_add_rPr().set("lang", "ko-KR")


def _set_font(run, family: str) -> None:
    from lxml import etree
    from pptx.oxml.ns import qn
    run.font.name = family
    rp = run._r.get_or_add_rPr()
    for old in rp.findall(qn("a:ea")):
        rp.remove(old)
    ea = etree.Element(qn("a:ea"))
    ea.set("typeface", family)
    rp.find(qn("a:latin")).addnext(ea)


def write_para(tf, text, *, size, color, family="Arial", bold=False, italic=False,
               align: str = "left", first=False, bullet=False):
    from pptx.util import Pt
    from pptx.enum.text import PP_ALIGN
    if first and len(tf.paragraphs) == 1 and not tf.paragraphs[0].runs:
        p = tf.paragraphs[0]
    else:
        p = tf.add_paragraph()
    p.alignment = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER,
                   "right": PP_ALIGN.RIGHT}.get(align, PP_ALIGN.LEFT)
    run = p.add_run()
    _keep_words(p, run)
    run.text = text or ""
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    _set_font(run, family)
    run.font.color.rgb = Skin.rgb(color)
    if bullet:
        _set_bullet(p)
    return p


def add_text(slide, left, top, width, height, text, *, size, color, family="Arial",
             bold=False, align="left", anchor="top"):
    tb = add_textbox(slide, left, top, width, height, anchor=anchor)
    write_para(tb.text_frame, text, size=size, color=color, family=family,
               bold=bold, align=align, first=True)
    return tb


def _set_bullet(paragraph):
    from pptx.oxml.ns import qn
    from lxml import etree
    pPr = paragraph._p.get_or_add_pPr()
    for tag in ("a:buChar", "a:buAutoNum", "a:buNone"):
        for el in pPr.findall(qn(tag)):
            pPr.remove(el)
    bu = etree.SubElement(pPr, qn("a:buChar"))
    bu.set("char", "•")
    pPr.set("indent", "-228600"); pPr.set("marL", "228600")


def _apply_fill_line(s, fill, line, line_width):
    if fill is None:
        s.fill.background()
    else:
        s.fill.solid(); s.fill.fore_color.rgb = Skin.rgb(fill)
    if line is None:
        s.line.fill.background()
    else:
        s.line.color.rgb = Skin.rgb(line)
        if line_width is not None:
            from pptx.util import Pt
            s.line.width = Pt(line_width)
    try:
        s.shadow.inherit = False
    except Exception:
        pass


def add_shape(slide, mso_shape, left, top, width, height, *, fill=None, line=None,
              line_width=None):
    from pptx.util import Inches
    s = slide.shapes.add_shape(mso_shape, Inches(left), Inches(top), Inches(width), Inches(height))
    _apply_fill_line(s, fill, line, line_width)
    return s


def add_rect(slide, left, top, width, height, *, fill=None, line=None, line_width=None):
    from pptx.enum.shapes import MSO_SHAPE
    return add_shape(slide, MSO_SHAPE.RECTANGLE, left, top, width, height,
                     fill=fill, line=line, line_width=line_width)


def add_rounded(slide, left, top, width, height, *, fill=None, line=None, line_width=None):
    from pptx.enum.shapes import MSO_SHAPE
    return add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height,
                     fill=fill, line=line, line_width=line_width)


def add_oval(slide, left, top, width, height, *, fill=None, line=None, line_width=None):
    from pptx.enum.shapes import MSO_SHAPE
    return add_shape(slide, MSO_SHAPE.OVAL, left, top, width, height,
                     fill=fill, line=line, line_width=line_width)


def add_line(slide, x1, y1, x2, y2, *, color, width_pt=0.75, dash=None):
    from pptx.util import Inches, Pt
    ln = slide.shapes.add_connector(1, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    ln.line.color.rgb = Skin.rgb(color)
    ln.line.width = Pt(width_pt)
    if dash is not None:
        ln.line.dash_style = dash
    from pptx.oxml.ns import qn
    from lxml import etree
    etree.SubElement(ln._element.spPr, qn("a:effectLst"))
    return ln


def add_gradient(slide, left, top, width, height, stops: Sequence[tuple], *,
                 angle: float = 90.0, line=None):
    from pptx.util import Inches
    from pptx.enum.shapes import MSO_SHAPE
    s = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(left), Inches(top),
                               Inches(width), Inches(height))
    if line is None:
        s.line.fill.background()
    else:
        s.line.color.rgb = Skin.rgb(line)
    try:
        s.shadow.inherit = False
    except Exception:
        pass
    try:
        from pptx.oxml.ns import qn
        from lxml import etree
        spPr = s.fill._xPr

        for tag in ("a:noFill", "a:solidFill", "a:gradFill", "a:blipFill",
                    "a:pattFill", "a:grpFill"):
            for el in spPr.findall(qn(tag)):
                spPr.remove(el)
        grad = etree.SubElement(spPr, qn("a:gradFill"))
        gsLst = etree.SubElement(grad, qn("a:gsLst"))
        for pos, hexc in stops:
            gs = etree.SubElement(gsLst, qn("a:gs"))
            gs.set("pos", str(int(max(0.0, min(1.0, pos)) * 100000)))
            srgb = etree.SubElement(gs, qn("a:srgbClr"))
            srgb.set("val", str(hexc).lstrip("#"))
        lin = etree.SubElement(grad, qn("a:lin"))
        lin.set("ang", str(int(angle * 60000)))
        lin.set("scaled", "1")

        ln_el = spPr.find(qn("a:ln"))
        if ln_el is not None:
            spPr.remove(grad); spPr.insert(list(spPr).index(ln_el), grad)
    except Exception:
        s.fill.solid()
        s.fill.fore_color.rgb = Skin.rgb(stops[0][1] if stops else "1F3864")
    return s


def add_table(slide, left, top, width, height, rows: int, cols: int, *, skin: Skin,
              header=True, col_widths: Optional[Sequence[float]] = None):
    from pptx.util import Inches
    gf = slide.shapes.add_table(rows, cols, Inches(left), Inches(top),
                                Inches(width), Inches(height))
    tbl = gf.table
    if col_widths:
        for i, w in enumerate(col_widths[:cols]):
            tbl.columns[i].width = Inches(w)
    return tbl


def fill_cell(cell, text, *, skin: Skin, size=12, color=None, bold=False,
              fill=None, align="left"):
    from pptx.util import Pt
    from pptx.enum.text import PP_ALIGN
    if fill is not None:
        cell.fill.solid(); cell.fill.fore_color.rgb = Skin.rgb(fill)
    else:
        cell.fill.background()
    tf = cell.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.alignment = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER,
                   "right": PP_ALIGN.RIGHT}.get(align, PP_ALIGN.LEFT)
    run = p.add_run()
    _keep_words(p, run)
    run.text = str(text) if text is not None else ""
    run.font.size = Pt(size)
    run.font.bold = bold
    _set_font(run, skin.family())
    run.font.color.rgb = Skin.rgb(color or skin.ink)
    return cell


def add_chart(slide, chart_type: str, left, top, width, height, *,
              categories: Sequence[str], series: Sequence[tuple], skin: Skin):
    from pptx.util import Inches
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    tmap = {
        "bar": XL_CHART_TYPE.BAR_CLUSTERED,
        "column": XL_CHART_TYPE.COLUMN_CLUSTERED,
        "line": XL_CHART_TYPE.LINE,
        "pie": XL_CHART_TYPE.PIE,
    }
    xt = tmap.get(chart_type, XL_CHART_TYPE.COLUMN_CLUSTERED)
    data = CategoryChartData()
    data.categories = list(categories)
    for name, vals in series:
        data.add_series(str(name), tuple(vals))
    gf = slide.shapes.add_chart(xt, Inches(left), Inches(top), Inches(width),
                                Inches(height), data)
    return gf.chart


def add_picture(slide, image_path, left, top, width=None, height=None):
    from pptx.util import Inches
    kw = {}
    if width is not None:
        kw["width"] = Inches(width)
    if height is not None:
        kw["height"] = Inches(height)
    return slide.shapes.add_picture(str(image_path), Inches(left), Inches(top), **kw)


def add_title(slide, text, skin: Skin, *, top=0.4, with_bar=True):
    if with_bar:
        add_rect(slide, 0, 0, 0.22, EMU_H_IN, fill=skin.accent)
    return add_text(slide, 0.55, top, EMU_W_IN - 0.9, 1.0, text,
                    size=skin.fsize("section", 28), color=skin.ink,
                    family=skin.family(), bold=True)


def add_review_note(slide, skin: Skin, slide_data: dict):
    rn = (slide_data.get("review_needed") or []) + \
         [f"(미결) {q}" for q in (slide_data.get("open_questions") or [])]
    if not rn:
        return
    tb = add_textbox(slide, 0.7, 6.4, 12.0, 0.9)
    tf = tb.text_frame
    for i, r in enumerate(rn):
        write_para(tf, "🔴 " + str(r), size=skin.fsize("small", 12),
                   color=skin.flag, family=skin.family(), first=(i == 0))
