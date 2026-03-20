"""
Agent 2b — Excel Scorecard Generation

Generates a multi-sheet Excel workbook from the agent2_handoff dict.
Uses openpyxl only.
"""

import datetime
import json
import re
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.comments import Comment

OPENPYXL_AVAILABLE = True

FILLS = {
    'STRICT': 'C6EFCE',
    'MODERATE': 'FFEB9C',
    'FAIL': 'FFC7CE',
    'BLACK': '000000',
    'PASS': 'C6EFCE',
    'HIGH': 'FFC7CE',
    'MEDIUM': 'FFEB9C',
    'LOW': 'C6EFCE',
    'DEFAULT': 'FFFFFF',
}

CAT_FILL = PatternFill('solid', fgColor='003366')
CAT_FONT = Font(color='FFFFFF', bold=True)
HEADER_FONT = Font(bold=True)
BLACK_FONT = Font(color='FFFFFF')


def _make_fill(color_code: str):
    return PatternFill('solid', fgColor=color_code)


class Agent2bScorecard:
    def __init__(self, base_dir: str):
        self.base_dir = Path(base_dir)
        self.schema = self._load_schema()
        # Sort criteria by column_order
        self._sorted_criteria = sorted(
            self.schema['criteria'], key=lambda c: c.get('column_order', 99)
        )

    def run(self, agent2_handoff: dict) -> str:
        if not OPENPYXL_AVAILABLE:
            raise RuntimeError('openpyxl is required for scorecard generation')

        deal_id = agent2_handoff['deal_id']
        company_name = agent2_handoff.get('company_name', 'Unknown')
        safe_name = re.sub(r'[^\w\-]', '_', company_name).strip('_')
        date_str = datetime.date.today().isoformat()

        out_dir = self.base_dir / 'scorecards' / deal_id
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f'{safe_name}_scorecard_{date_str}.xlsx'

        wb = openpyxl.Workbook()
        # Remove default sheet, create named sheets
        default = wb.active
        default.title = 'Deal Scorecard'
        ws_scorecard = default
        ws_legend = wb.create_sheet('Legend')
        ws_gaps = wb.create_sheet('Research Gaps')
        ws_notes = wb.create_sheet('Detailed Notes')

        self._build_scorecard_sheet(ws_scorecard, agent2_handoff)
        self._build_legend_sheet(ws_legend, date_str, deal_id)
        self._build_gaps_sheet(ws_gaps, agent2_handoff.get('research_gaps', []))
        self._build_notes_sheet(ws_notes, agent2_handoff)

        wb.save(str(out_path))

        # Also append to master tracker
        self.append_to_master(agent2_handoff)

        return str(out_path)

    # ------------------------------------------------------------------
    # Master tracker: append one row per deal
    # ------------------------------------------------------------------

    MASTER_PATH_TEMPLATE = 'scorecards/master_deal_tracker_{year}.xlsx'

    def append_to_master(self, handoff: dict):
        """
        Open (or create) the master tracker and append one row for this deal.
        The master file lives at /scorecards/master_deal_tracker_{YYYY}.xlsx
        Structure mirrors the individual scorecard: same category headers,
        same colour coding, one row per deal — newest at the bottom.
        """
        year = datetime.date.today().year
        master_path = self.base_dir / self.MASTER_PATH_TEMPLATE.format(year=year)
        master_path.parent.mkdir(parents=True, exist_ok=True)

        criteria_results = handoff.get('criteria', {})
        company_name     = handoff.get('company_name', 'Unknown')
        deal_id          = handoff.get('deal_id', '')
        deal_type        = handoff.get('deal_type_confirmed', 'unknown')
        overall          = handoff.get('overall_assessment', {})
        date_str         = datetime.date.today().isoformat()

        FIXED_COLS  = ['Date Added', 'Deal ID', 'Company Name', 'Deal Type']
        crit_cols   = [(c['field_id'], c['label'], c['category'])
                       for c in self._sorted_criteria]
        TAIL_COLS   = ['Overall Verdict', 'S / M / F / B', 'Data Coverage %', 'IC Memo']

        all_headers = FIXED_COLS + [c[1] for c in crit_cols] + TAIL_COLS

        # ── Build the data row ────────────────────────────────────────
        row_values = [date_str, deal_id, company_name, deal_type.capitalize()]

        for fid, label, _ in crit_cols:
            result = criteria_results.get(fid, {})
            val = result.get('extracted_value')
            if val is None:
                row_values.append('N/A')
            elif isinstance(val, float):
                row_values.append(str(round(val, 2)))
            else:
                row_values.append(str(val))

        verdict    = overall.get('preliminary_verdict', 'N/A')
        strict_c   = overall.get('strict_count', 0)
        mod_c      = overall.get('moderate_count', 0)
        fail_c     = overall.get('fail_count', 0)
        black_c    = overall.get('black_count', 0)
        coverage   = overall.get('confidence_pct', 0)
        memo_path  = ''  # will be filled in by orchestrator if needed

        row_values += [
            verdict,
            f'{strict_c}S / {mod_c}M / {fail_c}F / {black_c}B',
            f'{coverage}%',
            memo_path,
        ]

        # ── Open or create workbook ───────────────────────────────────
        if master_path.exists():
            wb = openpyxl.load_workbook(str(master_path))
            ws = wb.active
            is_new = False
        else:
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = 'Deal Pipeline'
            is_new = True

        if is_new:
            self._write_master_headers(ws, FIXED_COLS, crit_cols, TAIL_COLS, all_headers)

        # ── Append data row ───────────────────────────────────────────
        next_row = ws.max_row + 1
        ws.row_dimensions[next_row].height = 22

        for col_idx, value in enumerate(row_values, start=1):
            cell = ws.cell(row=next_row, column=col_idx, value=value)
            cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)

        # Colour criteria cells
        for i, (fid, label, _) in enumerate(crit_cols):
            col = len(FIXED_COLS) + 1 + i
            cell = ws.cell(row=next_row, column=col)
            result = criteria_results.get(fid, {})
            sat = result.get('satisfaction', 'BLACK')
            fill_key = sat if sat in FILLS else 'DEFAULT'
            cell.fill = _make_fill(FILLS[fill_key])
            if sat == 'BLACK':
                cell.font = BLACK_FONT

        # Colour verdict cell
        verdict_col = len(FIXED_COLS) + len(crit_cols) + 1
        vcell = ws.cell(row=next_row, column=verdict_col)
        if 'PROCEED' in verdict and 'CAUTION' not in verdict and 'NOT' not in verdict:
            vcell.fill = _make_fill('C6EFCE')
            vcell.font = Font(bold=True)
        elif 'CAUTION' in verdict:
            vcell.fill = _make_fill('FFEB9C')
            vcell.font = Font(bold=True)
        elif 'FAIL' in verdict or 'NOT' in verdict or 'PASS' in verdict:
            vcell.fill = _make_fill('FFC7CE')
            vcell.font = Font(bold=True)
        elif 'INSUFFICIENT' in verdict:
            vcell.fill = _make_fill('000000')
            vcell.font = Font(color='FFFFFF', bold=True)

        wb.save(str(master_path))
        return str(master_path)

    def _write_master_headers(self, ws, fixed_cols, crit_cols, tail_cols, all_headers):
        """Write the two-row header block on a brand-new master file."""
        total_cols = len(all_headers)

        # ── Row 1: category spans ─────────────────────────────────────
        ws.row_dimensions[1].height = 20

        # Fixed cols — dark navy, no category label
        for col in range(1, len(fixed_cols) + 1):
            cell = ws.cell(row=1, column=col, value='')
            cell.fill = CAT_FILL
            cell.font = CAT_FONT

        # Category merged spans
        prev_cat = None
        cat_start = len(fixed_cols) + 1
        cat_spans = []
        for i, (fid, label, category) in enumerate(crit_cols):
            col_1b = len(fixed_cols) + 1 + i
            if category != prev_cat:
                if prev_cat is not None:
                    cat_spans.append((prev_cat, cat_start, col_1b - 1))
                prev_cat = category
                cat_start = col_1b
        if prev_cat is not None:
            cat_spans.append((prev_cat, cat_start, len(fixed_cols) + len(crit_cols)))

        for cat_name, c_start, c_end in cat_spans:
            for c in range(c_start, c_end + 1):
                cell = ws.cell(row=1, column=c, value='')
                cell.fill = CAT_FILL
                cell.font = CAT_FONT
                cell.alignment = Alignment(horizontal='center', vertical='center')
            ws.cell(row=1, column=c_start, value=cat_name)
            if c_start != c_end:
                ws.merge_cells(start_row=1, start_column=c_start,
                               end_row=1, end_column=c_end)

        # Tail cols
        for i in range(len(tail_cols)):
            col = len(fixed_cols) + len(crit_cols) + 1 + i
            cell = ws.cell(row=1, column=col, value='')
            cell.fill = CAT_FILL
            cell.font = CAT_FONT

        # ── Row 2: metric headers ─────────────────────────────────────
        ws.row_dimensions[2].height = 35
        for col_idx, label in enumerate(all_headers, start=1):
            cell = ws.cell(row=2, column=col_idx, value=label)
            cell.font = HEADER_FONT
            cell.fill = _make_fill('D9E1F2')
            cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)

        # Freeze at E3 (after Date Added, Deal ID, Company, Deal Type)
        ws.freeze_panes = 'E3'

        # Column widths
        ws.column_dimensions['A'].width = 14  # Date
        ws.column_dimensions['B'].width = 20  # Deal ID
        ws.column_dimensions['C'].width = 28  # Company
        ws.column_dimensions['D'].width = 14  # Type
        for i in range(len(crit_cols)):
            col_letter = get_column_letter(len(fixed_cols) + 1 + i)
            ws.column_dimensions[col_letter].width = 18
        # Tail cols
        for i, tc in enumerate(tail_cols):
            col_letter = get_column_letter(len(fixed_cols) + len(crit_cols) + 1 + i)
            ws.column_dimensions[col_letter].width = 24 if i == 0 else 16

        # Print settings
        ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
        ws.print_title_rows = '1:2'

    # ------------------------------------------------------------------
    # Sheet 1: Deal Scorecard
    # ------------------------------------------------------------------

    def _build_scorecard_sheet(self, ws, handoff: dict):
        criteria_results = handoff.get('criteria', {})
        company_name = handoff.get('company_name', 'Unknown')
        deal_type = handoff.get('deal_type_confirmed', 'unknown')
        overall = handoff.get('overall_assessment', {})

        # Build column layout
        # Fixed columns: Company Name (1), Deal Type (2)
        # Then one col per criterion in column_order
        # Final cols: Overall Verdict, Supplementary Notes

        FIXED_COLS = ['Company Name', 'Deal Type']
        crit_cols = []  # (field_id, label, category)
        for c in self._sorted_criteria:
            crit_cols.append((c['field_id'], c['label'], c['category']))
        TAIL_COLS = ['Overall Verdict', 'Supplementary Notes']

        all_col_labels = FIXED_COLS + [c[1] for c in crit_cols] + TAIL_COLS
        total_cols = len(all_col_labels)

        # --- Row 1: Category headers (merged) ---
        # Build category spans
        # Fixed cols: span 1 each (no category)
        # Criteria cols: group by category
        # Tail cols: span 1 each
        row1_cells = ['', '']  # placeholders for fixed
        prev_cat = None
        cat_spans = []  # (category, col_start_1based, col_end_1based)
        cat_start = len(FIXED_COLS) + 1  # 1-based, starting after fixed cols
        cat_col_count = 0

        for i, (fid, label, category) in enumerate(crit_cols):
            col_1based = len(FIXED_COLS) + 1 + i
            if category != prev_cat:
                if prev_cat is not None:
                    cat_spans.append((prev_cat, cat_start, col_1based - 1))
                prev_cat = category
                cat_start = col_1based
                cat_col_count = 1
            else:
                cat_col_count += 1

        if prev_cat is not None:
            cat_spans.append((prev_cat, cat_start, len(FIXED_COLS) + len(crit_cols)))

        # Write row 1
        ws.row_dimensions[1].height = 20
        # Fixed headers (blank in row 1)
        for col_idx in range(1, len(FIXED_COLS) + 1):
            cell = ws.cell(row=1, column=col_idx, value='')
            cell.fill = CAT_FILL
            cell.font = CAT_FONT

        # Category merged cells
        for cat_name, c_start, c_end in cat_spans:
            for c in range(c_start, c_end + 1):
                cell = ws.cell(row=1, column=c, value='')
                cell.fill = CAT_FILL
                cell.font = CAT_FONT
                cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
            ws.cell(row=1, column=c_start, value=cat_name)
            if c_start != c_end:
                ws.merge_cells(
                    start_row=1, start_column=c_start,
                    end_row=1, end_column=c_end
                )

        # Tail headers row 1
        for i, lbl in enumerate(TAIL_COLS):
            col = len(FIXED_COLS) + len(crit_cols) + 1 + i
            cell = ws.cell(row=1, column=col, value='')
            cell.fill = CAT_FILL
            cell.font = CAT_FONT

        # --- Row 2: Metric headers ---
        ws.row_dimensions[2].height = 30
        for col_idx, label in enumerate(all_col_labels, start=1):
            cell = ws.cell(row=2, column=col_idx, value=label)
            cell.font = HEADER_FONT
            cell.alignment = Alignment(horizontal='center', vertical='center',
                                       wrap_text=True)
            cell.fill = _make_fill('D9E1F2')

        # --- Row 3: Data row ---
        ws.row_dimensions[3].height = 25
        row_data = []

        # Fixed cols
        row_data.append(company_name)
        row_data.append(deal_type.capitalize())

        # Criteria cols
        for fid, label, category in crit_cols:
            result = criteria_results.get(fid, {})
            val = result.get('extracted_value')
            if val is None:
                display = 'N/A'
            elif isinstance(val, float):
                display = str(round(val, 2))
            else:
                display = str(val)
            row_data.append(display)

        # Tail cols
        verdict = overall.get('preliminary_verdict', 'N/A')
        strict_c = overall.get('strict_count', 0)
        mod_c = overall.get('moderate_count', 0)
        fail_c = overall.get('fail_count', 0)
        black_c = overall.get('black_count', 0)
        row_data.append(verdict)
        row_data.append(
            f'{strict_c}S / {mod_c}M / {fail_c}F / {black_c}B'
        )

        for col_idx, value in enumerate(row_data, start=1):
            cell = ws.cell(row=3, column=col_idx, value=value)
            cell.alignment = Alignment(horizontal='center', vertical='center',
                                       wrap_text=True)

        # Apply colours to criteria cells
        for i, (fid, label, category) in enumerate(crit_cols):
            col = len(FIXED_COLS) + 1 + i
            cell = ws.cell(row=3, column=col)
            result = criteria_results.get(fid, {})
            satisfaction = result.get('satisfaction', 'BLACK')
            fill_key = satisfaction if satisfaction in FILLS else 'DEFAULT'
            cell.fill = _make_fill(FILLS[fill_key])
            if satisfaction == 'BLACK':
                cell.font = BLACK_FONT
            # Add comment if qualitative_notes present
            notes = result.get('qualitative_notes', '')
            if notes:
                comment = Comment(notes, 'DealIntake')
                comment.width = 300
                comment.height = 80
                cell.comment = comment

        # Colour verdict cell
        verdict_col = len(FIXED_COLS) + len(crit_cols) + 1
        verdict_cell = ws.cell(row=3, column=verdict_col)
        if 'PROCEED' in verdict and 'CAUTION' not in verdict and 'NOT' not in verdict:
            verdict_cell.fill = _make_fill('C6EFCE')
        elif 'CAUTION' in verdict:
            verdict_cell.fill = _make_fill('FFEB9C')
        elif 'FAIL' in verdict or 'NOT' in verdict:
            verdict_cell.fill = _make_fill('FFC7CE')
        elif 'INSUFFICIENT' in verdict:
            verdict_cell.fill = _make_fill('000000')
            verdict_cell.font = BLACK_FONT

        # Freeze panes at C3
        ws.freeze_panes = 'C3'

        # Auto-fit column widths
        for col_idx in range(1, total_cols + 1):
            col_letter = get_column_letter(col_idx)
            max_len = 15
            for row_num in range(1, 4):
                cell = ws.cell(row=row_num, column=col_idx)
                if cell.value:
                    max_len = max(max_len, len(str(cell.value)))
            ws.column_dimensions[col_letter].width = min(max_len + 2, 40)

        # Print settings
        ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
        ws.print_title_rows = '1:2'

    # ------------------------------------------------------------------
    # Sheet 2: Legend
    # ------------------------------------------------------------------

    def _build_legend_sheet(self, ws, date_str: str, deal_id: str):
        ws.column_dimensions['A'].width = 25
        ws.column_dimensions['B'].width = 50
        ws.column_dimensions['C'].width = 30

        ws.append(['Deal Intake Scorecard — Legend'])
        ws['A1'].font = Font(bold=True, size=14)
        ws.append([])
        ws.append(['Generated', date_str])
        ws.append(['Deal ID', deal_id])
        ws.append([])

        ws.append(['Colour', 'Meaning', 'Threshold'])
        for cell in ws[ws.max_row]:
            cell.font = HEADER_FONT
            cell.fill = _make_fill('D9E1F2')

        colour_rows = [
            ('GREEN', 'STRICT — meets target threshold', 'See criteria below'),
            ('YELLOW', 'MODERATE — marginal / borderline', 'Near threshold'),
            ('RED', 'FAIL — below minimum acceptable', 'Below floor'),
            ('BLACK', 'BLACK / MISSING — not in source', 'Data gap'),
        ]
        fill_colors = ['C6EFCE', 'FFEB9C', 'FFC7CE', '000000']
        font_colors = ['000000', '000000', '000000', 'FFFFFF']
        for (lbl, meaning, thresh), fc, fnt in zip(colour_rows, fill_colors, font_colors):
            ws.append([lbl, meaning, thresh])
            row = ws.max_row
            ws.cell(row=row, column=1).fill = _make_fill(fc)
            ws.cell(row=row, column=1).font = Font(color=fnt)

        ws.append([])
        ws.append(['Category Thresholds'])
        ws[f'A{ws.max_row}'].font = Font(bold=True, size=12)
        ws.append([])

        for criterion in self._sorted_criteria:
            ws.append([criterion['label'], criterion['category'],
                       criterion.get('thresholds', {}).get('STRICT', {}).get('condition', '')])
            ws.cell(row=ws.max_row, column=1).font = HEADER_FONT

    # ------------------------------------------------------------------
    # Sheet 3: Research Gaps
    # ------------------------------------------------------------------

    def _build_gaps_sheet(self, ws, gaps: list):
        ws.column_dimensions['A'].width = 30
        ws.column_dimensions['B'].width = 20
        ws.column_dimensions['C'].width = 50
        ws.column_dimensions['D'].width = 15

        ws.append(['Research Gaps'])
        ws['A1'].font = Font(bold=True, size=14)
        ws.append([])

        headers = ['Field', 'Category', 'Description', 'Priority']
        ws.append(headers)
        for cell in ws[ws.max_row]:
            cell.font = HEADER_FONT
            cell.fill = _make_fill('D9E1F2')

        for gap in gaps:
            ws.append([
                gap.get('label', gap.get('field_id', '')),
                gap.get('category', ''),
                gap.get('description', ''),
                gap.get('priority', ''),
            ])
            row = ws.max_row
            priority = gap.get('priority', '')
            fill_key = priority if priority in FILLS else 'DEFAULT'
            ws.cell(row=row, column=4).fill = _make_fill(FILLS[fill_key])

    # ------------------------------------------------------------------
    # Sheet 4: Detailed Notes
    # ------------------------------------------------------------------

    def _build_notes_sheet(self, ws, handoff: dict):
        ws.column_dimensions['A'].width = 25
        ws.column_dimensions['B'].width = 70

        ws.append(['Detailed Notes & Evidence'])
        ws['A1'].font = Font(bold=True, size=14)
        ws.append([])

        ws.append(['Field', 'Evidence'])
        for cell in ws[ws.max_row]:
            cell.font = HEADER_FONT
            cell.fill = _make_fill('D9E1F2')

        criteria = handoff.get('criteria', {})
        for fid, result in criteria.items():
            evidence = result.get('evidence', '')
            label = result.get('label', fid)
            ws.append([label, evidence])
            ws.cell(row=ws.max_row, column=2).alignment = Alignment(wrap_text=True)

        ws.append([])
        ws.append(['HITL Resolutions'])
        ws[f'A{ws.max_row}'].font = Font(bold=True)
        for trigger in handoff.get('human_loop_triggers', []):
            ws.append([trigger.get('type', ''), str(trigger)])

        ws.append([])
        ws.append(['Log Summary'])
        ws[f'A{ws.max_row}'].font = Font(bold=True)
        for entry in handoff.get('log_entries', [])[:20]:
            ws.append([entry.get('severity', ''), entry.get('action', '')])

    # ------------------------------------------------------------------
    # Schema loading
    # ------------------------------------------------------------------

    def _load_schema(self) -> dict:
        schema_path = self.base_dir / 'config' / 'investment_criteria_schema.json'
        with open(schema_path) as f:
            return json.load(f)
