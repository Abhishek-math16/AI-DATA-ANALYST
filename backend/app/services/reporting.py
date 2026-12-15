"""Shared, data-driven renderers for analysis and assurance reports."""
from __future__ import annotations

import csv
import html
import json
import os
import re
import uuid
import zipfile
from datetime import datetime, timezone
from io import BytesIO, StringIO
from pathlib import Path
from typing import Any

from fpdf import FPDF


def _text(value: Any) -> str:
    if value is None:
        return "Unavailable"
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=True, default=str)
    return str(value)


def analysis_report(payload: Any) -> dict[str, Any]:
    """Turn a validated analysis export request into a stable report document."""
    data = payload.model_dump() if hasattr(payload, "model_dump") else dict(payload)
    generated = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = data.get("verified_table") or []
    return {
        "title": "AI Data Analysis Report",
        "report_id": data.get("trace_id") or str(uuid.uuid4()),
        "generated_at": generated,
        "reporting_period": data.get("reporting_period") or "Selected analysis run",
        "analysis_request": data.get("question") or "Unavailable in this analysis record.",
        "business_context": data.get("business_context") or "No separate business context was recorded.",
        "dataset": {"filename": data.get("filename") or "Dataset", "active_focus": data.get("active_focus") or "Entire dataset", "rows_returned": len(rows), "source_metadata": data.get("dataset_metadata") or "Unavailable"},
        "execution": {"intent": data.get("intent_mode"), "provider": data.get("active_provider"), "steps": data.get("execution_steps") or [], "sql": data.get("sql_executed")},
        "summary": data.get("executive_summary") or "No executive summary was recorded for this run.",
        "conclusion": "This report reflects the selected recorded analysis; review the results, evaluation evidence, and warnings above.",
        "key_insights": data.get("key_insights") or [],
        "recommendations": data.get("recommendations") or [],
        "kpis": data.get("kpis") or [],
        "result_rows": rows,
        "charts": data.get("charts") or [],
        "evaluations": data.get("verification_badges") or {},
        "assurance": data.get("assurance") or {},
        "warnings": data.get("warnings") or [],
    }


def assurance_report(evidence: dict[str, Any], report_id: str, created_at: Any, dataset_name: str | None) -> dict[str, Any]:
    execution = evidence.get("execution") or {}
    analysis = evidence.get("analysis") or {}
    safety = evidence.get("safety") or {}
    evaluations = evidence.get("evaluations") or {}
    governance = evidence.get("governance") or {}
    narrative = evidence.get("answer_summary") or {}
    warnings = []
    if execution.get("status") in {"ERROR", "BLOCKED"}:
        warnings.append(f"Execution status: {execution['status']}")
    for control in safety.get("controls", []):
        if control.get("status") in {"FAILED", "BLOCKED", "ERROR", "WARNING"}:
            warnings.append(f"{control.get('name', 'Safety control')}: {control.get('status')}")
    for metric in evaluations.get("metrics", []):
        if metric.get("status") == "NOT_EVALUATED":
            warnings.append(f"{metric.get('name', 'Evaluation')}: not executed")
    return {
        "title": "AI Trust & Assurance Report", "report_id": report_id,
        "generated_at": created_at.isoformat() if hasattr(created_at, "isoformat") else _text(created_at),
        "reporting_period": "Single trace", "analysis_request": execution.get("question_redacted") or "Unavailable in stored evidence.",
        "business_context": "No separate business context was recorded.",
        "dataset": {"filename": dataset_name or "Unavailable", "active_focus": analysis.get("active_focus") or "Entire dataset", "rows_returned": len(analysis.get("result_rows") or []), "source_metadata": analysis.get("dataset_metadata") or "Unavailable"},
        "execution": {"intent": execution.get("intent"), "provider": execution.get("provider"), "steps": evidence.get("execution_steps") or [], "sql": analysis.get("sql_executed"), "trace_id": evidence.get("trace_id"), "latency_ms": execution.get("latency_ms"), "tokens": execution.get("tokens"), "provider_calls": execution.get("provider_calls") or []},
        "summary": narrative.get("executive_summary") or f"Analysis execution status: {execution.get('status', 'not recorded')}.",
        "conclusion": f"Recorded execution status: {execution.get('status', 'not recorded')}. Review the associated trace and any listed warnings before relying on the result.",
        "key_insights": narrative.get("key_insights") or [], "recommendations": narrative.get("recommendations") or [],
        "kpis": analysis.get("kpis") or [], "result_rows": analysis.get("result_rows") or [], "charts": analysis.get("charts") or [],
        "evaluations": evaluations, "safety": safety, "governance": governance, "observability": evidence.get("observability") or {"trace_id": evidence.get("trace_id"), "langfuse_synced": "NOT_RECORDED"}, "warnings": warnings,
        "technical_metadata": {"schema_version": evidence.get("schema_version"), "integrity_sha256": evidence.get("integrity_sha256")},
    }


def _pdf_safe(value: Any, unicode_supported: bool = False) -> str:
    text = _text(value)
    replacements = {"—": "-", "–": "-", "’": "'", "‘": "'", "“": '"', "”": '"', "•": "-", "…": "..."}
    for old, new in replacements.items():
        text = text.replace(old, new)
    return text if unicode_supported else text.encode("latin-1", "replace").decode("latin-1")


def _pdf_text(pdf: FPDF, value: Any) -> str:
    return _pdf_safe(value, bool(getattr(pdf, "unicode_font_enabled", False)))


class _ReportPDF(FPDF):
    unicode_font_enabled = False

    def set_font(self, family=None, style="", size=0):
        if self.unicode_font_enabled and family in {"Helvetica", "Arial"}:
            family = "ReportUnicode"
        return super().set_font(family, style, size)

    def header(self):
        if self.page_no() > 1:
            self.set_font("Helvetica", "B", 8)
            self.set_text_color(71, 85, 105)
            self.cell(0, 8, "AI DATA ANALYST  |  GOVERNANCE & ANALYTICS", align="L")
            self.ln(6)
            self.set_draw_color(203, 213, 225)
            self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
            self.ln(5)

    def footer(self):
        self.set_y(-13)
        self.set_draw_color(203, 213, 225)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.set_y(-11)
        self.set_font("Helvetica", "", 8)
        self.set_text_color(100, 116, 139)
        self.cell(0, 6, f"Confidential  |  Page {self.page_no()}", align="C")


def _pdf_heading(pdf: FPDF, title: str) -> None:
    pdf.set_x(pdf.l_margin)
    pdf.set_text_color(49, 46, 129)
    pdf.set_font("Helvetica", "B", 12)
    pdf.multi_cell(0, 7, _pdf_text(pdf, title), new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(30, 41, 59)
    pdf.ln(1)


def _pdf_paragraph(pdf: FPDF, value: Any, size: int = 9) -> None:
    pdf.set_x(pdf.l_margin)
    pdf.set_font("Helvetica", "", size)
    pdf.set_text_color(51, 65, 85)
    pdf.multi_cell(0, 5, _pdf_text(pdf, value), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(1)


def _pdf_kpi_chart(pdf: FPDF, kpis: list[dict[str, Any]]) -> None:
    values = []
    for item in kpis:
        raw = item.get("raw")
        if not isinstance(raw, (int, float)):
            match = re.search(r"-?\d+(?:\.\d+)?", str(item.get("value", "")).replace(",", ""))
            raw = float(match.group()) if match else None
        if isinstance(raw, (int, float)) and abs(raw) < 1e15:
            values.append((str(item.get("label") or "Metric"), float(raw)))
    if not values:
        return
    _pdf_heading(pdf, "Recorded KPI comparison")
    maximum = max(abs(value) for _, value in values) or 1
    label_width, bar_width = pdf.epw * .30, pdf.epw * .53
    if pdf.get_y() + 9 * len(values[:8]) > pdf.page_break_trigger:
        pdf.add_page()
    for label, value in values[:8]:
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Helvetica", "", 8)
        pdf.set_text_color(51, 65, 85)
        pdf.cell(label_width, 9, _pdf_text(pdf, label[:34]))
        pdf.set_fill_color(79, 70, 229)
        pdf.rect(pdf.get_x(), pdf.get_y() + 2, max(.7, bar_width * abs(value) / maximum), 5, style="F")
        pdf.set_x(pdf.l_margin + label_width + bar_width + 4)
        pdf.cell(0, 9, _pdf_text(pdf, f"{value:,.2f}"), new_x="LMARGIN", new_y="NEXT")


def _pdf_table(pdf: FPDF, rows: list[dict[str, Any]], max_rows: int = 40) -> None:
    if not rows:
        _pdf_paragraph(pdf, "No result rows were recorded.")
        return
    columns = list(rows[0].keys())[:8]
    widths = [pdf.epw / len(columns)] * len(columns)
    def row(values: list[str], fill: bool = False):
        line_height = 5
        max_lines = max(1, *(len(pdf.multi_cell(width - 2, line_height, _pdf_text(pdf, value), dry_run=True, output="LINES")) for width, value in zip(widths, values)))
        height = min(62, max_lines * line_height + 2)
        if pdf.get_y() + height > pdf.page_break_trigger:
            pdf.add_page()
        x, y = pdf.get_x(), pdf.get_y()
        for width, value in zip(widths, values):
            if fill:
                pdf.set_fill_color(238, 242, 255)
            pdf.rect(x, y, width, height, style="DF" if fill else "D")
            pdf.set_xy(x + 1, y + 1)
            pdf.set_font("Helvetica", "B" if fill else "", 7)
            shortened = value[:260] + ("... (see CSV or DOCX for full value)" if len(value) > 260 else "")
            pdf.multi_cell(width - 2, line_height, _pdf_text(pdf, shortened), max_line_height=line_height)
            x += width
        pdf.set_y(y + height)
        pdf.set_x(pdf.l_margin)
    row([str(key) for key in columns], True)
    for item in rows[:max_rows]:
        row([_text(item.get(key)) for key in columns])
    if len(rows) > max_rows:
        _pdf_paragraph(pdf, f"Showing {max_rows} of {len(rows)} recorded rows.", 8)


def render_pdf(report: dict[str, Any]) -> bytes:
    pdf = _ReportPDF(format="A4")
    font_sets = [
        (Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts", "arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf"),
        (Path("/usr/share/fonts/truetype/dejavu"), "DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans-Oblique.ttf", "DejaVuSans-BoldOblique.ttf"),
        (Path("/usr/share/fonts/truetype/liberation2"), "LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf", "LiberationSans-Italic.ttf", "LiberationSans-BoldItalic.ttf"),
    ]
    for directory, regular, bold, italic, bold_italic in font_sets:
        paths = [directory / name for name in (regular, bold, italic, bold_italic)]
        if all(path.is_file() for path in paths):
            for style, path in zip(("", "B", "I", "BI"), paths):
                pdf.add_font("ReportUnicode", style=style, fname=str(path))
            pdf.unicode_font_enabled = True
            break
    pdf.set_margins(18, 17, 18)
    pdf.set_auto_page_break(auto=True, margin=17)
    pdf.add_page()
    pdf.ln(38)
    pdf.set_text_color(49, 46, 129)
    pdf.set_font("Helvetica", "B", 24)
    pdf.multi_cell(0, 12, _pdf_text(pdf, report.get("title")), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(8)
    pdf.set_font("Helvetica", "", 11)
    pdf.set_text_color(71, 85, 105)
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(0, 7, _pdf_text(pdf, f"Report ID: {report.get('report_id')}"), new_x="LMARGIN", new_y="NEXT")
    pdf.multi_cell(0, 7, _pdf_text(pdf, f"Generated: {report.get('generated_at')}"), new_x="LMARGIN", new_y="NEXT")
    pdf.multi_cell(0, 7, _pdf_text(pdf, f"Reporting period: {report.get('reporting_period')}"), new_x="LMARGIN", new_y="NEXT")
    pdf.multi_cell(0, 7, _pdf_text(pdf, f"Dataset: {(report.get('dataset') or {}).get('filename')}"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(12)
    pdf.set_font("Helvetica", "I", 10)
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(0, 6, _pdf_text(pdf, "This report contains evidence recorded by the application for the selected analysis or trace. Unexecuted evaluations are identified explicitly."), new_x="LMARGIN", new_y="NEXT")
    pdf.add_page()

    sections: list[tuple[str, Any]] = [
        ("Executive summary", report.get("summary")),
        ("Analysis request and business context", f"Request: {report.get('analysis_request')}\nContext: {report.get('business_context')}"),
        ("Input dataset", report.get("dataset")),
        ("AI execution summary", report.get("execution")),
        ("Agent workflow and execution stages", (report.get("execution") or {}).get("steps") or []),
        ("SQL and analytical operations", (report.get("execution") or {}).get("sql") or "No SQL operation was recorded."),
        ("Key findings", report.get("key_insights") or []),
        ("Recommendations", report.get("recommendations") or []),
        ("Evaluation evidence", report.get("evaluations") or {}),
        ("AI safety and guardrails", (report.get("safety") or {}).get("controls") or []),
        ("Governance and policy controls", (report.get("governance") or {}).get("controls") or []),
        ("Trace and observability references", report.get("observability") or {}),
        ("Warnings and limitations", report.get("warnings") or []),
        ("Conclusion", report.get("conclusion") or "This report presents persisted evidence and status for the selected run."),
    ]
    for heading, value in sections:
        if value in (None, "", [], {}):
            continue
        _pdf_heading(pdf, heading)
        _pdf_paragraph(pdf, value)
    rows = report.get("result_rows") or []
    _pdf_kpi_chart(pdf, report.get("kpis") or [])
    if rows:
        _pdf_heading(pdf, "Recorded result rows")
        _pdf_table(pdf, rows)
    metadata = report.get("technical_metadata")
    if metadata:
        _pdf_heading(pdf, "Technical appendix")
        _pdf_paragraph(pdf, metadata, 8)
    return bytes(pdf.output())


def render_csv(report: dict[str, Any]) -> bytes:
    def cell(value: Any) -> str:
        text = _text(value)
        leading = text.lstrip(" \t\r")
        if leading.startswith(("=", "+", "-", "@")) and not re.fullmatch(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", leading):
            return "'" + text
        return text

    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["section", "key", "value"])
    for key, value in report.items():
        if key == "result_rows":
            continue
        if isinstance(value, dict):
            for child, content in value.items():
                writer.writerow([cell(key), cell(child), cell(content)])
        elif isinstance(value, list):
            for index, item in enumerate(value, 1):
                writer.writerow([cell(key), index, cell(item)])
        else:
            writer.writerow([cell(key), "", cell(value)])
    result_rows = report.get("result_rows") or []
    if result_rows:
        writer.writerow([])
        writer.writerow(["Recorded results"])
        keys = list(dict.fromkeys(key for row in result_rows for key in row))
        writer.writerow([cell(key) for key in keys])
        for item in result_rows:
            writer.writerow([cell(item.get(key)) for key in keys])
    return output.getvalue().encode("utf-8-sig")


def spreadsheet_safe(value: Any) -> Any:
    """Keep exported text literal in spreadsheet apps without altering numbers."""
    if isinstance(value, dict):
        safe_items = [(spreadsheet_safe(str(key)), spreadsheet_safe(item)) for key, item in value.items()]
        return dict(safe_items)
    if isinstance(value, list):
        return [spreadsheet_safe(item) for item in value]
    if not isinstance(value, str):
        return value
    leading = value.lstrip(" \t\r")
    if leading.startswith(("=", "+", "-", "@")) and not re.fullmatch(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", leading):
        return "'" + value
    return value


def render_html(report: dict[str, Any]) -> bytes:
    def esc(value: Any) -> str:
        return html.escape(_text(value))
    sections = [("Executive summary", report.get("summary")), ("Analysis request", report.get("analysis_request")), ("Business context", report.get("business_context")), ("Dataset", report.get("dataset")), ("Execution", report.get("execution")), ("Trace and observability", report.get("observability")), ("Key findings", report.get("key_insights")), ("Recommendations", report.get("recommendations")), ("Evaluations", report.get("evaluations")), ("Safety", report.get("safety")), ("Governance", report.get("governance")), ("Warnings and limitations", report.get("warnings")), ("Conclusion", report.get("conclusion"))]
    body = [f"<h2>{esc(title)}</h2><pre>{esc(value)}</pre>" for title, value in sections if value not in (None, "", [], {})]
    rows = report.get("result_rows") or []
    if rows:
        columns = list(dict.fromkeys(column for row in rows for column in row))
        head = "".join(f"<th>{esc(column)}</th>" for column in columns)
        data_rows = "".join("<tr>" + "".join(f"<td>{esc(row.get(column))}</td>" for column in columns) + "</tr>" for row in rows)
        body.append(f"<h2>Recorded results</h2><table><thead><tr>{head}</tr></thead><tbody>{data_rows}</tbody></table>")
    title = esc(report.get("title"))
    metadata = esc(f"Report ID {report.get('report_id')} · Generated {report.get('generated_at')} · {report.get('reporting_period')}")
    page = f"<!doctype html><html lang=\"en\"><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>{title}</title><style>body{{font:15px/1.55 Arial,sans-serif;color:#1e293b;max-width:1000px;margin:40px auto;padding:0 24px}}header{{border-bottom:3px solid #4f46e5;padding-bottom:18px;margin-bottom:28px}}h1,h2{{color:#312e81}}h2{{font-size:19px;margin-top:26px}}pre{{font:inherit;white-space:pre-wrap;overflow-wrap:anywhere}}table{{width:100%;border-collapse:collapse;font-size:13px}}th,td{{padding:8px;border:1px solid #cbd5e1;text-align:left;vertical-align:top;overflow-wrap:anywhere}}th{{background:#eef2ff}}footer{{margin-top:36px;padding-top:12px;border-top:1px solid #cbd5e1;color:#64748b;font-size:12px}}</style><body><header><h1>{title}</h1><p>{metadata}</p></header>{''.join(body)}<footer>Generated from recorded application analysis evidence.</footer></body></html>"
    return page.encode("utf-8")


def _docx_paragraph(text: Any, style: str = "Normal") -> str:
    value = html.escape(_text(text))
    return f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr><w:r><w:t xml:space="preserve">{value}</w:t></w:r></w:p>'


def render_docx(report: dict[str, Any]) -> bytes:
    body = [_docx_paragraph(report.get("title"), "Title")]
    for label, key in (("Report ID", "report_id"), ("Generated", "generated_at"), ("Period", "reporting_period")):
        body.append(_docx_paragraph(f"{label}: {report.get(key)}"))
    sections = [("Executive summary", report.get("summary")), ("Analysis request", report.get("analysis_request")), ("Business context", report.get("business_context")), ("Dataset", report.get("dataset")), ("AI execution", report.get("execution")), ("Trace and observability", report.get("observability")), ("Key findings", report.get("key_insights")), ("Recommendations", report.get("recommendations")), ("Evaluation evidence", report.get("evaluations")), ("Safety controls", report.get("safety")), ("Governance", report.get("governance")), ("Warnings and limitations", report.get("warnings")), ("Conclusion", report.get("conclusion"))]
    for heading, content in sections:
        if content in (None, "", [], {}):
            continue
        body.append(_docx_paragraph(heading, "Heading1"))
        if isinstance(content, list):
            body.extend(_docx_paragraph(item, "ListBullet") for item in content)
        else:
            body.append(_docx_paragraph(content))
    rows = report.get("result_rows") or []
    if rows:
        body.append(_docx_paragraph("Recorded result rows", "Heading1"))
        keys = list(rows[0].keys())[:10]
        cells = "".join(f'<w:tc><w:tcPr><w:shd w:fill="E8EAFB"/></w:tcPr>{_docx_paragraph(key)}</w:tc>' for key in keys)
        table_rows = [f"<w:tr>{cells}</w:tr>"]
        for item in rows[:500]:
            table_rows.append("<w:tr>" + "".join(f"<w:tc>{_docx_paragraph(item.get(key))}</w:tc>" for key in keys) + "</w:tr>")
        body.append(f'<w:tbl><w:tblPr><w:tblBorders><w:top w:val="single" w:sz="4"/><w:left w:val="single" w:sz="4"/><w:bottom w:val="single" w:sz="4"/><w:right w:val="single" w:sz="4"/><w:insideH w:val="single" w:sz="4"/><w:insideV w:val="single" w:sz="4"/></w:tblBorders></w:tblPr>{"".join(table_rows)}</w:tbl>')
    document = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>{"".join(body)}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134"/></w:sectPr></w:body></w:document>'''
    styles = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:rPr><w:rFonts w:ascii="Aptos" w:hAnsi="Aptos"/><w:sz w:val="20"/></w:rPr></w:style><w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:rPr><w:b/><w:color w:val="312E81"/><w:sz w:val="36"/></w:rPr></w:style><w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:rPr><w:b/><w:color w:val="312E81"/><w:sz w:val="26"/></w:rPr></w:style><w:style w:type="paragraph" w:styleId="ListBullet"><w:name w:val="List Bullet"/></w:style></w:styles>'''
    out = BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>')
        archive.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        archive.writestr("word/document.xml", document)
        archive.writestr("word/styles.xml", styles)
        archive.writestr("word/_rels/document.xml.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
    return out.getvalue()


def safe_filename(value: str, suffix: str) -> str:
    base = re.sub(r"[^A-Za-z0-9_-]+", "_", value.rsplit(".", 1)[0]).strip("_") or "analysis_report"
    return f"{base}_report.{suffix}"
