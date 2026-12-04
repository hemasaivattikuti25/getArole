import os
import sys
import base64
import urllib.request
import docx
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn

DOCS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCX_OUTPUT_PATH = os.path.join(DOCS_DIR, "getArole_Complete_System_Architecture_and_UML.docx")
CACHE_DIR = os.path.join(DOCS_DIR, "diagrams")
os.makedirs(CACHE_DIR, exist_ok=True)

# ── XML & Styling Helpers ──────────────────────────────────────────────────────

def set_cell_background(cell, fill_hex):
    tcPr = cell._tc.get_or_add_tcPr()
    tcPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>'))

def set_cell_margins(cell, top=140, bottom=140, left=180, right=180):
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement('w:tcMar')
    for m, val in [('top', top), ('bottom', bottom), ('left', left), ('right', right)]:
        node = OxmlElement(f'w:{m}')
        node.set(qn('w:w'), str(val))
        node.set(qn('w:type'), 'dxa')
        tcMar.append(node)
    tcPr.append(tcMar)

def set_table_borders(table, color="CBD5E1", sz="4", val="single"):
    tblPr = table._tbl.tblPr
    borders = parse_xml(f'''
        <w:tblBorders {nsdecls("w")}>
            <w:top w:val="{val}" w:sz="{sz}" w:space="0" w:color="{color}"/>
            <w:left w:val="none"/>
            <w:bottom w:val="{val}" w:sz="{sz}" w:space="0" w:color="{color}"/>
            <w:right w:val="none"/>
            <w:insideH w:val="{val}" w:sz="{sz}" w:space="0" w:color="{color}"/>
            <w:insideV w:val="none"/>
        </w:tblBorders>
    ''')
    tblPr.append(borders)

def make_header_repeat(table):
    trPr = table.rows[0]._tr.get_or_add_trPr()
    trPr.append(parse_xml(f'<w:tblHeader {nsdecls("w")}/>'))

def add_footer_page_number(run):
    fld1 = parse_xml(r'<w:fldChar %s w:fldCharType="begin"/>' % nsdecls('w'))
    instr = parse_xml(r'<w:instrText %s xml:space="preserve"> PAGE </w:instrText>' % nsdecls('w'))
    fld2 = parse_xml(r'<w:fldChar %s w:fldCharType="separate"/>' % nsdecls('w'))
    fld3 = parse_xml(r'<w:fldChar %s w:fldCharType="end"/>' % nsdecls('w'))
    run._r.append(fld1)
    run._r.append(instr)
    run._r.append(fld2)
    run._r.append(fld3)

# ── Specialized Callouts ───────────────────────────────────────────────────────

CALLOUT_STYLES = {
    "ARCHITECTURAL TENET": {
        "fill": "F0F9FF",       # soft light blue
        "border": "0284C7",     # sky-600
        "title_color": (3, 105, 161), # sky-700
        "icon": "📌"
    },
    "SECURITY & ZERO TRUST": {
        "fill": "F0FDF4",       # soft light green
        "border": "16A34A",     # green-600
        "title_color": (21, 128, 61), # green-700
        "icon": "🛡️"
    },
    "RESILIENCE & FAILOVER": {
        "fill": "FFFBEB",       # soft light amber
        "border": "D97706",     # amber-600
        "title_color": (180, 83, 9), # amber-700
        "icon": "⚡"
    },
    "SRE BENCHMARK TARGET": {
        "fill": "FAF5FF",       # soft light purple
        "border": "9333EA",     # purple-600
        "title_color": (126, 34, 206), # purple-700
        "icon": "📊"
    }
}

def add_callout(doc, text: str, category: str = "ARCHITECTURAL TENET"):
    style = CALLOUT_STYLES.get(category, CALLOUT_STYLES["ARCHITECTURAL TENET"])
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = tbl.cell(0, 0)
    set_cell_background(cell, style["fill"])
    set_cell_margins(cell, top=160, bottom=160, left=200, right=200)
    
    tcPr = cell._tc.get_or_add_tcPr()
    borders = parse_xml(f'''
        <w:tcBorders {nsdecls("w")}>
            <w:left w:val="single" w:sz="28" w:space="0" w:color="{style['border']}"/>
            <w:top w:val="none"/>
            <w:right w:val="none"/>
            <w:bottom w:val="none"/>
        </w:tcBorders>
    ''')
    tcPr.append(borders)
    
    p = cell.paragraphs[0]
    p.paragraph_format.space_before = Pt(3)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.line_spacing = 1.15
    
    r_title = p.add_run(f"{style['icon']} {category}: ")
    r_title.bold = True
    r_title.font.name = "Arial"
    r_title.font.size = Pt(10)
    r_title.font.color.rgb = RGBColor(*style["title_color"])
    
    r_text = p.add_run(text)
    r_text.font.name = "Arial"
    r_text.font.size = Pt(9.5)
    r_text.font.color.rgb = RGBColor(30, 41, 59)
    
    p_after = doc.add_paragraph()
    p_after.paragraph_format.space_before = Pt(0)
    p_after.paragraph_format.space_after = Pt(4)

# ── Typography & Structure ─────────────────────────────────────────────────────

def add_heading_1(doc, text: str):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(22)
    p.paragraph_format.space_after = Pt(6)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    r.font.name = "Arial"
    r.font.size = Pt(15)
    r.bold = True
    r.font.color.rgb = RGBColor(15, 23, 42) # slate-900

def add_heading_2(doc, text: str):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(16)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    r.font.name = "Arial"
    r.font.size = Pt(12.5)
    r.bold = True
    r.font.color.rgb = RGBColor(30, 58, 138) # blue-900

def add_heading_3(doc, text: str):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    r.font.name = "Arial"
    r.font.size = Pt(10.5)
    r.bold = True
    r.font.color.rgb = RGBColor(71, 85, 105) # slate-600

def add_body_paragraph(doc, text: str):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(2)
    p.paragraph_format.space_after = Pt(6)
    p.paragraph_format.line_spacing = 1.15
    r = p.add_run(text)
    r.font.name = "Arial"
    r.font.size = Pt(10)
    r.font.color.rgb = RGBColor(51, 65, 85)
    return p

def add_bullet_item(doc, bold_prefix: str, text: str):
    p = doc.add_paragraph(style='List Bullet')
    p.paragraph_format.space_before = Pt(1)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.line_spacing = 1.15
    r_bold = p.add_run(bold_prefix)
    r_bold.font.name = "Arial"
    r_bold.font.size = Pt(9.5)
    r_bold.bold = True
    r_bold.font.color.rgb = RGBColor(15, 23, 42)
    
    r_text = p.add_run(f" {text}")
    r_text.font.name = "Arial"
    r_text.font.size = Pt(9.5)
    r_text.font.color.rgb = RGBColor(71, 85, 105)

def add_figure_card(doc, img_name: str, fig_number: str, fig_title: str, commentary: str):
    img_path = os.path.join(CACHE_DIR, f"{img_name}.png")
    
    # Header badge table
    tbl_badge = doc.add_table(rows=1, cols=1)
    tbl_badge.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell_b = tbl_badge.cell(0, 0)
    set_cell_background(cell_b, "F8FAFC")
    set_cell_margins(cell_b, top=100, bottom=100, left=160, right=160)
    
    tcPr = cell_b._tc.get_or_add_tcPr()
    borders = parse_xml(f'''
        <w:tcBorders {nsdecls("w")}>
            <w:left w:val="single" w:sz="24" w:space="0" w:color="0284C7"/>
            <w:top w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>
            <w:right w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>
            <w:bottom w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>
        </w:tcBorders>
    ''')
    tcPr.append(borders)
    
    p_b = cell_b.paragraphs[0]
    p_b.paragraph_format.space_before = Pt(1)
    p_b.paragraph_format.space_after = Pt(1)
    r_badge = p_b.add_run(f"FIGURE {fig_number}  |  ")
    r_badge.bold = True
    r_badge.font.name = "Arial"
    r_badge.font.size = Pt(9.5)
    r_badge.font.color.rgb = RGBColor(2, 132, 199)
    
    r_title = p_b.add_run(fig_title)
    r_title.bold = True
    r_title.font.name = "Arial"
    r_title.font.size = Pt(9.5)
    r_title.font.color.rgb = RGBColor(15, 23, 42)
    
    # Image paragraph
    if os.path.exists(img_path) and os.path.getsize(img_path) > 1000:
        p_img = doc.add_paragraph()
        p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_img.paragraph_format.space_before = Pt(8)
        p_img.paragraph_format.space_after = Pt(6)
        run_img = p_img.add_run()
        run_img.add_picture(img_path, width=Inches(6.4))
    else:
        p_err = doc.add_paragraph()
        p_err.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r_err = p_err.add_run(f"[Diagram Image Unavailable: {img_name}]")
        r_err.font.color.rgb = RGBColor(220, 38, 38)
    
    # Technical commentary box
    tbl_c = doc.add_table(rows=1, cols=1)
    tbl_c.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell_c = tbl_c.cell(0, 0)
    set_cell_background(cell_c, "F1F5F9")
    set_cell_margins(cell_c, top=120, bottom=120, left=160, right=160)
    
    tcPr_c = cell_c._tc.get_or_add_tcPr()
    borders_c = parse_xml(f'''
        <w:tcBorders {nsdecls("w")}>
            <w:left w:val="single" w:sz="18" w:space="0" w:color="94A3B8"/>
            <w:top w:val="none"/>
            <w:right w:val="none"/>
            <w:bottom w:val="none"/>
        </w:tcBorders>
    ''')
    tcPr_c.append(borders_c)
    
    p_c = cell_c.paragraphs[0]
    p_c.paragraph_format.space_before = Pt(2)
    p_c.paragraph_format.space_after = Pt(2)
    p_c.paragraph_format.line_spacing = 1.15
    
    r_c_bold = p_c.add_run("Architectural Flow Analysis: ")
    r_c_bold.bold = True
    r_c_bold.font.name = "Arial"
    r_c_bold.font.size = Pt(8.5)
    r_c_bold.font.color.rgb = RGBColor(30, 41, 59)
    
    r_c_text = p_c.add_run(commentary)
    r_c_text.font.name = "Arial"
    r_c_text.font.size = Pt(8.5)
    r_c_text.font.color.rgb = RGBColor(71, 85, 105)
    
    p_spacer = doc.add_paragraph()
    p_spacer.paragraph_format.space_before = Pt(0)
    p_spacer.paragraph_format.space_after = Pt(8)

# ── Main Document Construction ─────────────────────────────────────────────────

def build_executive_sdd_docx():
    print("Beginning Executive Publication-Grade Word Document generation...")
    doc = docx.Document()
    
    # Set Margins
    for sec in doc.sections:
        sec.top_margin = Inches(0.9)
        sec.bottom_margin = Inches(0.9)
        sec.left_margin = Inches(0.9)
        sec.right_margin = Inches(0.9)
        sec.different_first_page_header_footer = True
        
        # Configure Running Header (Pages 2+)
        hdr = sec.header
        p_hdr = hdr.paragraphs[0]
        p_hdr.paragraph_format.space_after = Pt(4)
        p_hdr.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        r_hdr1 = p_hdr.add_run("getArole AI  •  Enterprise System Architecture Specification  |  ")
        r_hdr1.font.name = "Arial"
        r_hdr1.font.size = Pt(8.5)
        r_hdr1.font.color.rgb = RGBColor(148, 163, 184)
        r_hdr2 = p_hdr.add_run("CONFIDENTIAL / SPEC-v2.0")
        r_hdr2.font.name = "Arial"
        r_hdr2.font.size = Pt(8.5)
        r_hdr2.bold = True
        r_hdr2.font.color.rgb = RGBColor(100, 116, 139)
        
        # Configure Running Footer (Pages 2+)
        ftr = sec.footer
        p_ftr = ftr.paragraphs[0]
        p_ftr.paragraph_format.space_before = Pt(4)
        r_ftr_l = p_ftr.add_run("getArole Engineering Team  •  Post-Fix Hardened Architecture (136 Passes) \t Page ")
        r_ftr_l.font.name = "Arial"
        r_ftr_l.font.size = Pt(8.5)
        r_ftr_l.font.color.rgb = RGBColor(148, 163, 184)
        add_footer_page_number(r_ftr_l)

    # ═══════════════════════════════════════════════════════════════════════════
    # COVER PAGE
    # ═══════════════════════════════════════════════════════════════════════════

    p_cov_space = doc.add_paragraph()
    p_cov_space.paragraph_format.space_before = Pt(36)
    
    p_brand = doc.add_paragraph()
    p_brand.paragraph_format.space_after = Pt(2)
    r_brand = p_brand.add_run("🌿 getArole AI TECHNOLOGIES")
    r_brand.font.name = "Arial"
    r_brand.font.size = Pt(13)
    r_brand.bold = True
    r_brand.font.color.rgb = RGBColor(5, 150, 105) # Emerald-600

    p_title = doc.add_paragraph()
    p_title.paragraph_format.space_before = Pt(4)
    p_title.paragraph_format.space_after = Pt(6)
    r_title = p_title.add_run("Complete System Design, Architecture & UML Specification")
    r_title.font.name = "Arial"
    r_title.font.size = Pt(26)
    r_title.bold = True
    r_title.font.color.rgb = RGBColor(15, 23, 42) # Slate-900

    p_sub = doc.add_paragraph()
    p_sub.paragraph_format.space_before = Pt(0)
    p_sub.paragraph_format.space_after = Pt(20)
    r_sub = p_sub.add_run("Clean Modular FastAPI Gateway, Zero-Cost Local ONNX Vector Matching, RS256 Zero-Trust Auth, and Dual-Pass AI Screening Architecture")
    r_sub.font.name = "Arial"
    r_sub.font.size = Pt(11.5)
    r_sub.font.color.rgb = RGBColor(71, 85, 105) # Slate-600

    # Decorative Horizontal Accent Bar
    tbl_bar = doc.add_table(rows=1, cols=2)
    tbl_bar.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell_bar1 = tbl_bar.cell(0, 0)
    cell_bar2 = tbl_bar.cell(0, 1)
    set_cell_background(cell_bar1, "059669") # emerald
    set_cell_background(cell_bar2, "0284C7") # blue
    set_cell_margins(cell_bar1, top=20, bottom=20, left=0, right=0)
    set_cell_margins(cell_bar2, top=20, bottom=20, left=0, right=0)
    cell_bar1.width = Inches(3.2)
    cell_bar2.width = Inches(3.2)
    
    p_sp = doc.add_paragraph()
    p_sp.paragraph_format.space_before = Pt(24)

    # Document Metadata Executive Card
    tbl_meta = doc.add_table(rows=7, cols=2)
    tbl_meta.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_borders(tbl_meta, color="E2E8F0", sz="6", val="single")
    
    meta_rows = [
        ("Document Identifier", "GETAROLE-ARCH-SPEC-2026-V2.0"),
        ("System Classification", "CONFIDENTIAL / ENGINEERING SPECIFICATION"),
        ("Architecture Version", "v2.0.0 (Clean Modular Post-Fix Architecture)"),
        ("Test Suite Validation", "136 / 136 Passing Tests (unit: 49, integration: 81, e2e: 6)"),
        ("Core Technology Stack", "Next.js 16.3.4 (Static Export) • FastAPI (backend/app.py) • Supabase pgvector • NVIDIA NIM 70B"),
        ("Lead Engineering Group", "getArole Core Architecture & Systems Engineering Team"),
        ("Publication Date", "December 2026")
    ]
    
    for idx, (label, val) in enumerate(meta_rows):
        c_lbl = tbl_meta.cell(idx, 0)
        c_val = tbl_meta.cell(idx, 1)
        c_lbl.width = Inches(2.2)
        c_val.width = Inches(4.2)
        set_cell_background(c_lbl, "F8FAFC")
        set_cell_background(c_val, "FFFFFF")
        set_cell_margins(c_lbl, top=70, bottom=70, left=120, right=120)
        set_cell_margins(c_val, top=70, bottom=70, left=120, right=120)
        
        p0 = c_lbl.paragraphs[0]
        p0.paragraph_format.space_before = Pt(0)
        p0.paragraph_format.space_after = Pt(0)
        r0 = p0.add_run(label)
        r0.bold = True
        r0.font.name = "Arial"
        r0.font.size = Pt(8.5)
        r0.font.color.rgb = RGBColor(30, 41, 59)
        
        p1 = c_val.paragraphs[0]
        p1.paragraph_format.space_before = Pt(0)
        p1.paragraph_format.space_after = Pt(0)
        r1 = p1.add_run(val)
        r1.font.name = "Arial"
        r1.font.size = Pt(8.5)
        r1.font.color.rgb = RGBColor(71, 85, 105)

    p_sp2 = doc.add_paragraph()
    p_sp2.paragraph_format.space_before = Pt(28)

    add_callout(
        doc,
        "This official document serves as the single source of truth for the technical design, failure modes, data models, and operational runbooks governing the getArole AI platform. All structural components have been forensic-tested and validated against live codebase implementations.",
        "EXECUTIVE ARCHITECTURAL SPECIFICATION"
    )

    doc.add_page_break()

    # ═══════════════════════════════════════════════════════════════════════════
    # TABLE OF CONTENTS & EXECUTIVE SUMMARY
    # ═══════════════════════════════════════════════════════════════════════════

    add_heading_1(doc, "Table of Contents")
    
    toc_items = [
        ("1. Executive Summary & Core Architectural Tenets", "Page 2"),
        ("2. High-Level System Context (C4 Context Model — Figure 01)", "Page 3"),
        ("3. Container & Subsystem Topology (C4 Level 2 — Figure 02)", "Page 4"),
        ("4. End-to-End Sequence Workflows & Execution Pipelines", "Page 5"),
        ("   4.1. Real-Time Job Discovery & Multi-Tier Fallback Retrieval (Figure 03)", "Page 5"),
        ("   4.2. Resume Parsing, Text Sanitization & Local Vectorization (Figure 04)", "Page 6"),
        ("   4.3. 5-Dimensional AI Candidate Fit Screening & Drafter-Reviewer (Figure 05)", "Page 7"),
        ("   4.4. Multi-Platform Scraper Ingestion & Dead-Letter Queue (DLQ) (Figure 06)", "Page 8"),
        ("5. Relational Data Architecture & Database Schema Model (ERD — Figure 07)", "Page 9"),
        ("6. Operational State Machine Specifications", "Page 10"),
        ("   6.1. Async Circuit Breaker Transitions (Figure 08)", "Page 10"),
        ("   6.2. Background Scraper Sync State Machine (Figure 09)", "Page 11"),
        ("   6.3. Candidate Job Application Pipeline Lifecycle (Figure 10)", "Page 12"),
        ("7. Comprehensive Failure Mode & Effects Analysis (FMEA) Matrix", "Page 13"),
        ("8. SRE Observability Probes, Latency Benchmarks & Health Check Architecture", "Page 14"),
        ("9. Verification, Test Certification & Production Sign-Off", "Page 15")
    ]
    
    tbl_toc = doc.add_table(rows=len(toc_items), cols=2)
    tbl_toc.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_borders(tbl_toc, color="F1F5F9", sz="4", val="single")
    for idx, (section_title, page_ref) in enumerate(toc_items):
        c_title = tbl_toc.cell(idx, 0)
        c_page = tbl_toc.cell(idx, 1)
        c_title.width = Inches(5.2)
        c_page.width = Inches(1.2)
        set_cell_background(c_title, "FFFFFF" if idx % 2 == 0 else "F8FAFC")
        set_cell_background(c_page, "FFFFFF" if idx % 2 == 0 else "F8FAFC")
        set_cell_margins(c_title, top=40, bottom=40, left=80, right=80)
        set_cell_margins(c_page, top=40, bottom=40, left=80, right=80)
        
        p_t = c_title.paragraphs[0]
        r_t = p_t.add_run(section_title)
        r_t.font.name = "Arial"
        r_t.font.size = Pt(9)
        if not section_title.startswith("   "):
            r_t.bold = True
            r_t.font.color.rgb = RGBColor(15, 23, 42)
        else:
            r_t.font.color.rgb = RGBColor(71, 85, 105)
            
        p_p = c_page.paragraphs[0]
        p_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        r_p = p_p.add_run(page_ref)
        r_p.font.name = "Arial"
        r_p.font.size = Pt(8.5)
        r_p.font.color.rgb = RGBColor(148, 163, 184)

    add_heading_1(doc, "1. Executive Summary & Core Architectural Tenets")
    add_body_paragraph(
        doc,
        "getArole AI is an enterprise-scale talent discovery and intelligent recruiting platform. Engineered to eliminate latency, recurring cloud inference expenses, and single-point-of-failure vulnerabilities, getArole combines static frontend distribution, local on-device machine learning, and multi-tier defensive fallbacks."
    )
    
    # SLA & KPI Matrix Table
    tbl_kpi = doc.add_table(rows=5, cols=4)
    tbl_kpi.alignment = WD_TABLE_ALIGNMENT.CENTER
    make_header_repeat(tbl_kpi)
    set_table_borders(tbl_kpi, color="CBD5E1", sz="4", val="single")
    
    kpi_headers = ["Architectural Dimension", "Codebase Implementation", "Design / SLO Target", "Resilience Fallback"]
    for c_idx, h_text in enumerate(kpi_headers):
        cell = tbl_kpi.cell(0, c_idx)
        cell.text = h_text
        set_cell_background(cell, "0F172A")
        set_cell_margins(cell, top=80, bottom=80, left=100, right=100)
        p = cell.paragraphs[0]
        r = p.runs[0]
        r.font.name = "Arial"
        r.font.size = Pt(8.5)
        r.bold = True
        r.font.color.rgb = RGBColor(255, 255, 255)
        
    kpi_data = [
        ("Vector Inference", "EmbeddingEngine (BAAI/bge-small-en-v1.5, 384-d)", "Local CPU execution, $0 external API cost", "Zero-vector graceful fallback (np.zeros(384))"),
        ("Database Search", "Supabase PostgreSQL 15 (pgvector HNSW, RLS)", "2.5s async timeout + 200ms slow-query threshold", "L1MemoryCache (15s TTL) & atomic data/jobs.json"),
        ("AI Evaluation", "NvidiaLLMService (Llama 3.1 70B, clamped 5D)", "Clamped [0, 10] 5D rubric + Drafter-Reviewer", "CircuitBreaker (5 fails/20s) -> Algorithmic ATS"),
        ("Client Availability", "Next.js 16.3.4 Static Export + services/hooks", "Clean static SPA served from backend/api/v1/pages.py", "Direct Supabase PostgREST -> Explicit Empty/Retry UI")
    ]
    
    for r_idx, row in enumerate(kpi_data, start=1):
        for c_idx, val in enumerate(row):
            cell = tbl_kpi.cell(r_idx, c_idx)
            cell.text = val
            set_cell_background(cell, "F8FAFC" if r_idx % 2 == 1 else "FFFFFF")
            set_cell_margins(cell, top=70, bottom=70, left=90, right=90)
            p = cell.paragraphs[0]
            r = p.runs[0]
            r.font.name = "Arial"
            r.font.size = Pt(8)
            r.font.color.rgb = RGBColor(30, 41, 59) if c_idx == 0 else RGBColor(71, 85, 105)
            if c_idx == 0:
                r.bold = True

    p_sp3 = doc.add_paragraph()
    p_sp3.paragraph_format.space_before = Pt(8)

    add_callout(
        doc,
        "By computing 384-dimensional dense embeddings locally on CPU via FastEmbed ONNX rather than proxying every query to external embedding APIs, getArole eliminates recurring vector API token costs and external embedding rate limits.",
        "ARCHITECTURAL TENET"
    )

    doc.add_page_break()

    # ═══════════════════════════════════════════════════════════════════════════
    # SECTION 2: SYSTEM CONTEXT (FIGURE 1)
    # ═══════════════════════════════════════════════════════════════════════════

    add_heading_1(doc, "2. High-Level System Context (C4 Context Model)")
    add_body_paragraph(
        doc,
        "The System Context Diagram defines the external actors interacting with getArole AI and the boundary integrations with third-party cloud infrastructure. All candidate traffic originates from authenticated web clients, while autonomous workers harvest live listings from enterprise career portals."
    )
    
    add_figure_card(
        doc,
        img_name="diagram_1_system_context",
        fig_number="01",
        fig_title="C4 Level 1 — System Context & External Integration Topology",
        commentary="The boundary strictly isolates browser client sessions, the unified FastAPI factory (backend/app.py), Supabase service_role pools, and external inference endpoints. Firebase Auth issues client ID tokens; backend/core/auth.py (FirebaseTokenVerifier) verifies RS256 JWTs against Google SecureToken X.509 certificates and fails closed in production, while get_user_lock() serializes profile and resume writes."
    )
    
    add_callout(
        doc,
        "All ingress AI/resume endpoints are guarded by SlidingWindowRateLimiter (10 to 25 req/min per trusted client IP), trusted proxy CIDR checks (TRUSTED_PROXY_CIDRS), fail-closed X-Admin-Key verification, and PIIRedactionFilter structured JSON logging.",
        "SECURITY & ZERO TRUST"
    )

    doc.add_page_break()

    # ═══════════════════════════════════════════════════════════════════════════
    # SECTION 3: CONTAINER & SUBSYSTEM ARCHITECTURE (FIGURE 2)
    # ═══════════════════════════════════════════════════════════════════════════

    add_heading_1(doc, "3. Container & Subsystem Topology (C4 Level 2)")
    add_body_paragraph(
        doc,
        "getArole AI is decomposed into 6 independent, decoupled subsystems communicating across clean interfaces. Each container is engineered to fail independently without bringing down adjacent services."
    )

    add_figure_card(
        doc,
        img_name="diagram_2_container_architecture",
        fig_number="02",
        fig_title="C4 Level 2 — Container & Subsystem Component Architecture",
        commentary="Subsystem 1 (Next.js 16.3.4 Client SPA) communicates via HTTPS REST to Subsystem 2 (backend/app.py create_app() unified ASGI gateway). Subsystem 3 (JobAggregator, SyncCoordinator, and backend/workers/job_sync_worker.py) harvests portals with city-aware deduplication and DLQ quarantine. Subsystem 4 (EmbeddingEngine & CosineRanker) executes locally on CPU."
    )

    add_heading_2(doc, "Subsystem Responsibility Matrix")
    
    tbl_sub = doc.add_table(rows=7, cols=3)
    tbl_sub.alignment = WD_TABLE_ALIGNMENT.CENTER
    make_header_repeat(tbl_sub)
    set_table_borders(tbl_sub, color="CBD5E1", sz="4", val="single")
    
    sub_headers = ["Subsystem Name", "Core Technical Stack", "Primary Responsibilities"]
    for c_idx, h_text in enumerate(sub_headers):
        cell = tbl_sub.cell(0, c_idx)
        cell.text = h_text
        set_cell_background(cell, "1E293B")
        set_cell_margins(cell, top=70, bottom=70, left=100, right=100)
        r = cell.paragraphs[0].runs[0]
        r.font.name = "Arial"
        r.font.size = Pt(8.5)
        r.bold = True
        r.font.color.rgb = RGBColor(255, 255, 255)
        
    sub_data = [
        ("1. Client SPA Tier", "Next.js 16.3.4, React 19.2.8, services/*, hooks/*", "Job Explorer (/explore), Kanban (/dashboard), Matches (/matches), Profile (/profile), Admin CRM (/crm)."),
        ("2. Unified ASGI Gateway", "backend/app.py, api/v1/*, core/*, Python 3.11+", "Single factory (main.py, Docker, Vercel), RS256 JWT auth, rate limiting, Prometheus, SAMEORIGIN builder CSP."),
        ("3. Ingestion & Worker", "connectors/*, ingestion_orchestrator.py, job_sync_worker.py", "City-aware dedup, SCRAPER_DLQ_REJECTED / SCRAPER_JOBS_FETCHED metrics, 5-stage cron, 45d soft reaper."),
        ("4. Semantic Vector Engine", "DocumentExtractor, EmbeddingEngine, CosineRanker", "PDF/DOCX/TXT extraction, SSRF URL filter, local 384-d ONNX vectors, POST /api/match-resume ranking."),
        ("5. AI Reasoning Engine", "NvidiaLLMService, EvaluationService, CircuitBreaker", "Clamped 5D rubric, guarded a_stream_chat, Drafter-Reviewer tailoring, Algorithmic ATS fallback."),
        ("6. Persistence & Cache", "Supabase PostgreSQL 15, pgvector HNSW, cache_store.py", "service_role RLS on PII tables, L1MemoryCache (15s TTL), atomic_write_json, get_user_lock (LRU 5,000).")
    ]
    
    for r_idx, (name, stack, resp) in enumerate(sub_data, start=1):
        for c_idx, val in enumerate([name, stack, resp]):
            cell = tbl_sub.cell(r_idx, c_idx)
            cell.text = val
            set_cell_background(cell, "F8FAFC" if r_idx % 2 == 1 else "FFFFFF")
            set_cell_margins(cell, top=60, bottom=60, left=80, right=80)
            r = cell.paragraphs[0].runs[0]
            r.font.name = "Arial"
            r.font.size = Pt(8)
            r.font.color.rgb = RGBColor(15, 23, 42) if c_idx == 0 else RGBColor(71, 85, 105)
            if c_idx == 0:
                r.bold = True

    doc.add_page_break()

    # ═══════════════════════════════════════════════════════════════════════════
    # SECTION 4: SEQUENCE WORKFLOWS (FIGURES 3, 4, 5, 6)
    # ═══════════════════════════════════════════════════════════════════════════

    add_heading_1(doc, "4. End-to-End Sequence Workflows & Execution Pipelines")
    
    add_heading_2(doc, "4.1. Real-Time Job Discovery & Multi-Tier Fallback Retrieval Flow")
    add_body_paragraph(
        doc,
        "Figure 03 charts the multi-tier failover retrieval pipeline executed whenever a user opens the Job Explorer or Matches page. JobDiscoveryService and JobRepository prioritize in-memory and L1 caching, with successive fallbacks to Supabase (2.5s async timeout), pooled REST, and atomic disk snapshots—while the frontend surfaces an explicit empty/error state rather than fabricating mock jobs."
    )
    add_figure_card(
        doc,
        img_name="diagram_3_seq_job_discovery",
        fig_number="03",
        fig_title="Sequence Diagram — Real-Time Job Discovery & Multi-Tier Retrieval",
        commentary="Step 1: useJobs -> jobsApi.fetchJobs() dispatches GET /api/jobs with pre-pagination filtering. Step 2: JobRepository checks L1MemoryCache (15s TTL). Step 3: Cache miss triggers Supabase async query (2.5s timeout). Step 4: On timeout/error, atomic data/jobs.json or sync PostgREST fallback is returned. Step 5: If FastAPI is offline, jobsApi queries Supabase PostgREST directly if configured, otherwise surfacing an explicit error/empty state with zero invented mock openings."
    )

    add_heading_2(doc, "4.2. Resume Parsing, Text Sanitization & Local Vectorization Flow")
    add_body_paragraph(
        doc,
        "Figure 04 models resume upload via POST /api/match-resume (and /api/parse-resume). DocumentExtractor parses PDF/DOCX/TXT streams in memory, strips unsafe SSRF/XSS links via _is_safe_url(), and passes extracted text to EmbeddingEngine and CosineRanker to return both candidate_profile and ranked matched_jobs."
    )
    add_figure_card(
        doc,
        img_name="diagram_4_seq_resume_ingest",
        fig_number="04",
        fig_title="Sequence Diagram — Resume Extraction, Vectorization & Candidate Profile Ingestion",
        commentary="DocumentExtractor (services/resume_service.py) enforces a 10MB payload ceiling and .pdf/.docx/.txt allowlist, extracting PDF text/annotations with PyMuPDF or XML paragraphs from DOCX. EmbeddingEngine computes 384-d ONNX vectors locally, and CosineRanker populates matched_jobs; on ONNX failure, np.zeros(384) and EMBEDDING_FALLBACK_TOTAL prevent hard crashes."
    )

    doc.add_page_break()

    add_heading_2(doc, "4.3. 5-Dimensional AI Candidate Fit Screening & Drafter-Reviewer Flow")
    add_body_paragraph(
        doc,
        "Figure 05 captures the screening pipeline across POST /api/v1/screener/screen (rate-limited, 1–50 PDFs) and POST /api/ai/deep-evaluate. NvidiaLLMService clamps all 5D rubric scores via _parse_clamped_score(), guards streaming via a_stream_chat(), and falls back through CircuitBreaker (fail_max=5, reset_timeout=20s) to the deterministic Algorithmic ATS engine."
    )
    add_figure_card(
        doc,
        img_name="diagram_5_seq_ai_screening",
        fig_number="05",
        fig_title="Sequence Diagram — AI Candidate Screening, 5D Rubric & Two-Pass Drafter-Reviewer",
        commentary="CircuitBreaker checks state before calling NVIDIA NIM. Under healthy conditions, 5D scores are clamped to [0.0, 10.0] and Drafter-Reviewer executes two-pass synthesis. On timeout, 429, or invalid JSON, regex extraction and _calculate_algorithmic_ats_score() guarantee calibrated scoring."
    )

    add_heading_2(doc, "4.4. Multi-Platform Scraper Harvesting & Dead-Letter Queue (DLQ) Flow")
    add_body_paragraph(
        doc,
        "Figure 06 models live syncs (SyncCoordinator in ingestion_orchestrator.py) and scheduled 5-stage worker runs (backend/workers/job_sync_worker.py invoked by scrape_cron.yml and scraper.yml). City-aware deduplication preserves multi-city requisitions, while invalid records are isolated to DLQ and telemetry."
    )
    add_figure_card(
        doc,
        img_name="diagram_6_seq_scraper_pipeline",
        fig_number="06",
        fig_title="Sequence Diagram — Scraper Ingestion, Jitter Backoff & DLQ Quarantine",
        commentary="SyncCoordinator acquires asyncio.Lock() (returning HTTP 409 on conflict), writes atomic JSON snapshots via atomic_write_json(), embeds records, and upserts confirmed batches to Supabase. JobAggregator increments SCRAPER_JOBS_FETCHED and SCRAPER_DLQ_REJECTED; job_sync_worker.py performs 45-day soft reaping only when cumulative_saved > 0."
    )

    doc.add_page_break()

    # ═══════════════════════════════════════════════════════════════════════════
    # SECTION 5: DATA ARCHITECTURE & ERD (FIGURE 7)
    # ═══════════════════════════════════════════════════════════════════════════

    add_heading_1(doc, "5. Relational Data Architecture & Database Schema Model (ERD)")
    add_body_paragraph(
        doc,
        "Figure 07 details the production schema implemented in Supabase PostgreSQL 15. The schema combines relational integrity constraints, JSONB flexibility for resume sections, and pgvector HNSW indexing for high-speed similarity search."
    )
    add_figure_card(
        doc,
        img_name="diagram_7_erd",
        fig_number="07",
        fig_title="Entity-Relationship Diagram (ERD / Supabase Schema)",
        commentary="Defined in backend/infrastructure/persistence/schema.sql: public.jobs stores 384-d vectors indexed by HNSW (vector_cosine_ops) and exposes public read-only SELECT only where is_deleted=false. All user PII tables (user_profiles, user_preferences, user_resumes) and recruiter tables (candidates, match_evaluations, applications) enforce service_role-only RLS."
    )

    add_heading_2(doc, "Schema Specification & RLS Indexing Strategy")
    
    tbl_schema = doc.add_table(rows=8, cols=4)
    tbl_schema.alignment = WD_TABLE_ALIGNMENT.CENTER
    make_header_repeat(tbl_schema)
    set_table_borders(tbl_schema, color="CBD5E1", sz="4", val="single")
    
    schema_headers = ["Table Name", "Primary Key", "Key Attributes & RLS Policy", "Index & Performance Optimizations"]
    for c_idx, h_text in enumerate(schema_headers):
        cell = tbl_schema.cell(0, c_idx)
        cell.text = h_text
        set_cell_background(cell, "0F172A")
        set_cell_margins(cell, top=70, bottom=70, left=90, right=90)
        r = cell.paragraphs[0].runs[0]
        r.font.name = "Arial"
        r.font.size = Pt(8.5)
        r.bold = True
        r.font.color.rgb = RGBColor(255, 255, 255)
        
    schema_data = [
        ("public.jobs", "TEXT id (hash)", "title, company, embedding vector(384), is_deleted | Public SELECT (active), service_role write", "HNSW vector_cosine_ops, GIN on title, partial active index"),
        ("public.candidates", "UUID id", "name, email, skills TEXT[], resume_embedding vector(384) | service_role RLS", "B-Tree on created_at"),
        ("public.match_evaluations", "UUID id", "candidate_id FK, job_id FK, fit_score_percent, rubric JSONB | service_role RLS", "FK ON DELETE CASCADE (soft-reaped jobs preserve history)"),
        ("public.applications", "UUID id", "candidate_id FK, job_id FK, status TEXT, applied_at | service_role RLS", "FK ON DELETE CASCADE"),
        ("public.user_profiles", "UUID id", "firebase_uid TEXT (UNIQUE), email, phone, headline | service_role RLS", "Unique B-Tree index on firebase_uid"),
        ("public.user_preferences", "UUID id", "firebase_uid TEXT (UNIQUE), roles[], workplace_type, salary_amt | service_role RLS", "Unique B-Tree index on firebase_uid"),
        ("public.user_resumes", "UUID id", "firebase_uid TEXT (UNIQUE), work_experience JSONB, raw_text | service_role RLS", "Unique constraint user_resumes_firebase_uid_key")
    ]
    
    for r_idx, (t_name, pk, attrs, idxs) in enumerate(schema_data, start=1):
        for c_idx, val in enumerate([t_name, pk, attrs, idxs]):
            cell = tbl_schema.cell(r_idx, c_idx)
            cell.text = val
            set_cell_background(cell, "F8FAFC" if r_idx % 2 == 1 else "FFFFFF")
            set_cell_margins(cell, top=60, bottom=60, left=80, right=80)
            r = cell.paragraphs[0].runs[0]
            r.font.name = "Arial"
            r.font.size = Pt(8)
            r.font.color.rgb = RGBColor(15, 23, 42) if c_idx == 0 else RGBColor(71, 85, 105)
            if c_idx == 0:
                r.bold = True

    doc.add_page_break()

    # ═══════════════════════════════════════════════════════════════════════════
    # SECTION 6: STATE MACHINES (FIGURES 8, 9, 10)
    # ═══════════════════════════════════════════════════════════════════════════

    add_heading_1(doc, "6. Operational State Machine Specifications")
    
    add_heading_2(doc, "6.1. Async Circuit Breaker Lifecycle (Closed, Open, Half-Open)")
    add_body_paragraph(
        doc,
        "Figure 08 specifies the runtime state transitions executed by backend/core/resilience.py (CircuitBreaker / AsyncCircuitBreaker). When NVIDIA NIM experiences high latency or 429 rate limits, the circuit trips from CLOSED to OPEN, instantly fast-failing both a_call_chat and a_stream_chat to algorithmic fallbacks before probing recovery in HALF-OPEN."
    )
    add_figure_card(
        doc,
        img_name="diagram_8_circuit_breaker_state",
        fig_number="08",
        fig_title="State Machine Diagram — Async Circuit Breaker Lifecycle",
        commentary="In CLOSED state, operations proceed normally. After fail_max=5 consecutive failures, state transitions to OPEN (Gauge=2). In OPEN state, requests fast-fail directly to the algorithmic fallback without consuming HTTP sockets. After reset_timeout=20.0s, state transitions to HALF-OPEN (Gauge=1) to allow a probe."
    )

    add_heading_2(doc, "6.2. Background Scraper Sync State Machine")
    add_body_paragraph(
        doc,
        "Figure 09 defines the operational states of SyncCoordinator (aliased as ManagedJobSyncEngine) in backend/services/ingestion_orchestrator.py. Mutual exclusion is enforced via asyncio.Lock, ensuring background ingestion never overloads database connection pools."
    )
    add_figure_card(
        doc,
        img_name="diagram_9_scraper_sync_state",
        fig_number="09",
        fig_title="State Machine Diagram — Managed Scraper Engine Lifecycle",
        commentary="The engine rests in IDLE. Upon trigger, execute_sync() attempts lock acquisition. If locked, HTTP 409 is returned. Otherwise, the engine transitions through FETCHING -> VALIDATING -> EMBEDDING -> UPSERTING, releasing the lock and updating SRE status timestamps upon completion."
    )

    doc.add_page_break()

    add_heading_2(doc, "6.3. Candidate Job Application Pipeline Lifecycle")
    add_body_paragraph(
        doc,
        "Figure 10 details the candidate-facing application lifecycle managed through the frontend Kanban tracker. Each stage transition updates the public.applications table and updates user dashboard analytics."
    )
    add_figure_card(
        doc,
        img_name="diagram_10_application_lifecycle",
        fig_number="10",
        fig_title="State Machine Diagram — Candidate Application Pipeline Lifecycle",
        commentary="Candidates transition applications from SAVED to APPLIED upon submitting their package. Active applications advance to INTERVIEW (with interview date notes) or REJECTED. Successful interviews culminate in OFFER (ACCEPTED or DECLINED), while stale bookmarks are ARCHIVED."
    )

    doc.add_page_break()

    # ═══════════════════════════════════════════════════════════════════════════
    # SECTION 7: FAILURE & FALLBACK ANALYSIS MATRIX
    # ═══════════════════════════════════════════════════════════════════════════

    add_heading_1(doc, "7. Comprehensive Failure Mode & Effects Analysis (FMEA) Matrix")
    add_body_paragraph(
        doc,
        "The following engineering matrix outlines the 10 critical failure vectors across the platform, documenting the exact failure trigger, automated detection probe, fallback execution path, and client-visible impact."
    )

    tbl_fmea = doc.add_table(rows=11, cols=5)
    tbl_fmea.alignment = WD_TABLE_ALIGNMENT.CENTER
    make_header_repeat(tbl_fmea)
    set_table_borders(tbl_fmea, color="CBD5E1", sz="4", val="single")
    
    fmea_headers = ["Subsystem", "Failure Trigger", "Detection Probe", "Automated Fallback Path", "Client-Visible Impact"]
    for c_idx, h_text in enumerate(fmea_headers):
        cell = tbl_fmea.cell(0, c_idx)
        cell.text = h_text
        set_cell_background(cell, "0F172A")
        set_cell_margins(cell, top=70, bottom=70, left=80, right=80)
        r = cell.paragraphs[0].runs[0]
        r.font.name = "Arial"
        r.font.size = Pt(8)
        r.bold = True
        r.font.color.rgb = RGBColor(255, 255, 255)
        
    fmea_data = [
        ("1. Job Discovery", "FastAPI backend unreachable", "Axios catch in jobsApi.fetchJobs()", "Direct Supabase PostgREST -> explicit empty/retry UI", "Zero fabricated mock jobs; clear retry prompt"),
        ("2. Authentication", "Invalid JWT / missing cert in prod", "FirebaseTokenVerifier RS256 check", "Fail closed to guest_user (401) in production; clean logout", "Prevents spoofed X-Firebase-UID account takeover"),
        ("3. Page Routing", "frontend/out/ static asset missing", "os.path.exists() in api/v1/pages.py", "Falls back to frontend/public/ -> clean HTML fallback", "Zero raw 500 stack traces; SAMEORIGIN on builders"),
        ("4. API Gateway", "Unhandled runtime exception", "Global handlers in backend/app.py", "JSON error payload with X-Request-ID or HTML 500", "Uniform across local, Docker, and Vercel entrypoints"),
        ("5. Supabase DB", "Pool exhaustion or timeout (>2.5s)", "asyncio.timeout(2.5) in JobRepository", "L1MemoryCache (15s TTL) -> atomic data/jobs.json -> sync REST", "Filtered queries isolated; zero cache poisoning"),
        ("6. Vector Engine", "ONNX cache error or model failure", "Startup 384-d probe in EmbeddingEngine", "Re-init default cache -> np.zeros(384) + EMBEDDING_FALLBACK_TOTAL", "No ZeroDivisionError; graceful keyword degradation"),
        ("7. Neural AI (NIM)", "NIM 429, timeout, or open breaker", "CircuitBreaker (5 fails / 20s) + _parse_clamped_score", "Guarded a_stream_chat + Deterministic 5D Algorithmic ATS", "Bounded [0, 10] scores; zero hung streams"),
        ("8. Resume Parsing", "Corrupt PDF or SSRF/XSS links", "fitz.open() exception & _is_safe_url()", "OpenXML DOCX -> UTF-8 decode; unsafe URIs stripped", "10MB limit enforced; safe links extracted"),
        ("9. Web Scrapers", "HTTP 403/429 or <50% valid schema", "_validate_payload() in JobAggregator", "Full-jitter backoff -> SCRAPER_DLQ_REJECTED quarantine", "Broken portal isolated; healthy boards continue"),
        ("10. Scraper Sync", "Concurrent trigger or 0 upserts", "asyncio.Lock() & cumulative_saved check", "HTTP 409 Conflict; 45-day soft reaper skipped on 0 writes", "Prevents race conditions and preserves job history")
    ]
    
    for r_idx, row in enumerate(fmea_data, start=1):
        for c_idx, val in enumerate(row):
            cell = tbl_fmea.cell(r_idx, c_idx)
            cell.text = val
            set_cell_background(cell, "F8FAFC" if r_idx % 2 == 1 else "FFFFFF")
            set_cell_margins(cell, top=50, bottom=50, left=70, right=70)
            r = cell.paragraphs[0].runs[0]
            r.font.name = "Arial"
            r.font.size = Pt(7.5)
            r.font.color.rgb = RGBColor(15, 23, 42) if c_idx == 0 else RGBColor(71, 85, 105)
            if c_idx == 0:
                r.bold = True

    add_callout(
        doc,
        "Every fallback mechanism in this FMEA matrix is covered by the automated test pyramid across tests/unit/, tests/integration/, and tests/e2e/ (136 passed, 0 failed), including test_architecture_and_hardening.py, test_pre_release_regression.py, and test_api_edge_cases.py.",
        "RESILIENCE & FAILOVER"
    )

    doc.add_page_break()

    # ═══════════════════════════════════════════════════════════════════════════
    # SECTION 8: SRE OBSERVABILITY & PROBES
    # ═══════════════════════════════════════════════════════════════════════════

    add_heading_1(doc, "8. SRE Observability Probes, Target SLOs & Health Check Architecture")
    add_body_paragraph(
        doc,
        "getArole AI incorporates SRE-grade observability endpoints engineered for automated container orchestration (Docker HEALTHCHECK, Kubernetes probes, Prometheus/Grafana):"
    )
    add_bullet_item(doc, "Liveness Probe (/healthz):", "Zero-dependency probe validating that the ASGI worker process is alive, returning {'status': 'alive', 'pid': os.getpid()}.")
    add_bullet_item(doc, "Readiness Probe (/readyz):", "Probes Supabase jobs connectivity (1.5s timeout) and asserts FastEmbed 384-d vector generation. Returns HTTP 503 if FastEmbed fails or 200 degraded if Supabase is disconnected.")
    add_bullet_item(doc, "Prometheus Metrics & Alerts (/metrics, monitoring/alerts.yml):", "Exposes http_request_duration_seconds, circuit_breaker_state, llm_fallback_total, scraper_dlq_rejected_total, scraper_jobs_fetched_total{scraper=...}, embedding_fallback_total, and supabase_query_duration_seconds.")

    add_heading_2(doc, "Engineering Target SLOs (Instrumented for Live Telemetry)")
    
    tbl_bench = doc.add_table(rows=6, cols=4)
    tbl_bench.alignment = WD_TABLE_ALIGNMENT.CENTER
    make_header_repeat(tbl_bench)
    set_table_borders(tbl_bench, color="CBD5E1", sz="4", val="single")
    
    bench_headers = ["Operation / Route", "Target p50 SLO", "Target p95 SLO", "Observability / Fallback Guard"]
    for c_idx, h_text in enumerate(bench_headers):
        cell = tbl_bench.cell(0, c_idx)
        cell.text = h_text
        set_cell_background(cell, "1E293B")
        set_cell_margins(cell, top=70, bottom=70, left=90, right=90)
        r = cell.paragraphs[0].runs[0]
        r.font.name = "Arial"
        r.font.size = Pt(8.5)
        r.bold = True
        r.font.color.rgb = RGBColor(255, 255, 255)
        
    bench_data = [
        ("GET /healthz (Liveness)", "<5ms (target)", "<10ms (target)", "Container HEALTHCHECK liveness"),
        ("GET /readyz (Readiness)", "<25ms (target)", "<60ms (target)", "1.5s Supabase timeout + 384-d probe"),
        ("GET /api/jobs (L1 Cache Hit)", "<10ms (target)", "<25ms (target)", "15s L1 TTL + 2.5s DB timeout + snapshot"),
        ("POST /api/match-resume", "<50ms (target)", "<120ms (target)", "10MB cap + local ONNX CosineRanker"),
        ("POST /api/ai/deep-evaluate", "<1.5s (target)", "<3.0s (target)", "CircuitBreaker -> Algorithmic ATS")
    ]
    
    for r_idx, row in enumerate(bench_data, start=1):
        for c_idx, val in enumerate(row):
            cell = tbl_bench.cell(r_idx, c_idx)
            cell.text = val
            set_cell_background(cell, "F8FAFC" if r_idx % 2 == 1 else "FFFFFF")
            set_cell_margins(cell, top=60, bottom=60, left=80, right=80)
            r = cell.paragraphs[0].runs[0]
            r.font.name = "Arial"
            r.font.size = Pt(8)
            r.font.color.rgb = RGBColor(15, 23, 42) if c_idx == 0 else RGBColor(71, 85, 105)
            if c_idx == 0:
                r.bold = True

    add_callout(
        doc,
        "The latency figures above are engineering target SLOs monitored by monitoring/grafana_dashboard.json and monitoring/alerts.yml (e.g., SlowQueryBudgetBurn >200ms, ScraperDeadLetterQueueSpike, EmbeddingModelFailed); live production SLA telemetry should be collected from deployed environments.",
        "SRE BENCHMARK TARGET"
    )

    doc.add_page_break()

    # ═══════════════════════════════════════════════════════════════════════════
    # SECTION 9: VERIFICATION & SIGN-OFF
    # ═══════════════════════════════════════════════════════════════════════════

    add_heading_1(doc, "9. Verification, Test Certification & Production Readiness")
    add_body_paragraph(
        doc,
        "The clean modular architecture documented herein has undergone comprehensive local verification across unit, integration, security, and UI test suites. Remaining live external infrastructure checks are tracked in docs/PROJECT_AUDIT_2026-12-02.md."
    )
    
    add_bullet_item(doc, "Automated Test Pyramid (136 Passed, 0 Failed):", "49 tests in tests/unit/ (5D Drafter-Reviewer, extraction quality, scraper resilience, SDET hardening), 81 tests in tests/integration/ (API edge cases, architecture hardening, audit compliance, business logic, CRM access, OWASP security, pre-release regression), and 6 tests in tests/e2e/ (UI layout & utility checks).")
    add_bullet_item(doc, "Canonical ASGI Entrypoint & 3-Stage Docker:", "backend/app.py (create_app) powers main.py, backend/api/index.py, and Dockerfile (node:20-alpine export -> python:3.11-slim-bookworm wheels -> UID 10001 runtime with --workers 1 and --proxy-headers).")
    add_bullet_item(doc, "Zero-Trust Auth & RLS Hardening:", "FirebaseTokenVerifier validates RS256 JWTs via Google X.509 certificates (fail-closed in production); schema.sql locks user_profiles, user_preferences, user_resumes, and recruiter tables to service_role.")
    add_bullet_item(doc, "Frontend Static Export (Next.js 16.3.4):", "Statically exported into frontend/out/ with real /api/parse-resume upload, Suspense-wrapped explore filters, admin-gated CRM with formula-safe CSV export, and zero synthetic mock jobs.")

    p_sp4 = doc.add_paragraph()
    p_sp4.paragraph_format.space_before = Pt(16)

    # Formal Architectural Sign-Off Box
    tbl_sign = doc.add_table(rows=4, cols=2)
    tbl_sign.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_borders(tbl_sign, color="CBD5E1", sz="4", val="single")
    
    sign_rows = [
        ("Codebase & Local Test Verification", "136 / 136 PASSED (Unit, Integration, E2E)"),
        ("Security & OWASP Compliance", "VERIFIED IN CODE (RS256 JWT, service_role RLS, Trusted Proxy CIDR, CSV/XSS/SSRF guards)"),
        ("External Live Environment Gate", "PENDING LIVE CHECKS (Deployed Supabase grants, live Firebase/NIM keys, Docker build)"),
        ("Lead Systems Architect Sign-Off", "getArole AI Core Engineering Team  •  December 2026")
    ]
    
    for r_idx, (label, val) in enumerate(sign_rows):
        c_lbl = tbl_sign.cell(r_idx, 0)
        c_val = tbl_sign.cell(r_idx, 1)
        c_lbl.width = Inches(2.6)
        c_val.width = Inches(3.8)
        set_cell_background(c_lbl, "F8FAFC")
        set_cell_background(c_val, "FFFFFF")
        set_cell_margins(c_lbl, top=70, bottom=70, left=100, right=100)
        set_cell_margins(c_val, top=70, bottom=70, left=100, right=100)
        
        p0 = c_lbl.paragraphs[0]
        r0 = p0.add_run(label)
        r0.bold = True
        r0.font.name = "Arial"
        r0.font.size = Pt(8.5)
        r0.font.color.rgb = RGBColor(15, 23, 42)
        
        p1 = c_val.paragraphs[0]
        r1 = p1.add_run(val)
        r1.font.name = "Arial"
        r1.font.size = Pt(8.5)
        r1.bold = (r_idx == 0)
        r1.font.color.rgb = RGBColor(5, 150, 105) if r_idx == 0 else RGBColor(71, 85, 105)

    p_final = doc.add_paragraph()
    p_final.paragraph_format.space_before = Pt(24)
    p_final.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_fin = p_final.add_run("— End of Architectural Specification Document —")
    r_fin.font.name = "Arial"
    r_fin.font.size = Pt(9)
    r_fin.italic = True
    r_fin.font.color.rgb = RGBColor(148, 163, 184)

    doc.save(DOCX_OUTPUT_PATH)
    print(f"✅ Saved Executive Word Document to: {DOCX_OUTPUT_PATH}")

if __name__ == "__main__":
    build_executive_sdd_docx()
