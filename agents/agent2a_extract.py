"""
Agent 2a — Data Extraction & Scoring

Extracts investment criteria from raw text and tables, scores each field
against thresholds, and produces a structured agent2_handoff dict.

All extraction is regex/keyword-based — no external AI calls.
"""

import datetime
import json
import re
from pathlib import Path


class Agent2aExtractor:
    def __init__(self, base_dir: str):
        self.base_dir = Path(base_dir)
        self.schema = self._load_schema()
        self._field_map = {c['field_id']: c for c in self.schema['criteria']}
        self._critical_fields = set(self.schema['critical_fields'])

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def run(self, agent1_handoff: dict) -> dict:
        log_entries = []
        raw_text = agent1_handoff['extracted_content']['raw_text']
        tables = agent1_handoff['extracted_content']['tables']
        deal_id = agent1_handoff['deal_id']
        classification = agent1_handoff.get('classification', {})

        company_name = self._extract_company_name(
            classification.get('companies_detected', []), raw_text
        )
        log_entries.append(self._log('INFO', f'Company identified: {company_name}'))

        # Pass 1: extract all non-DSCR criteria
        criteria = {}
        for criterion in self.schema['criteria']:
            fid = criterion['field_id']
            if fid == 'dscr_post_acquisition':
                continue
            result = self._extract_criterion(criterion, raw_text, tables, log_entries)
            criteria[fid] = result

        # Pass 2: compute DSCR using extracted revenue/ebitda/ev
        dscr_calc = self._calculate_dscr(criteria, raw_text, log_entries)
        criteria['dscr_post_acquisition'] = dscr_calc['criterion_result']

        # Build research gaps
        research_gaps = self._build_research_gaps(criteria)

        # Overall assessment
        overall = self._compute_overall_assessment(criteria)
        log_entries.append(self._log('INFO',
            f"Assessment: {overall['preliminary_verdict']} "
            f"(S={overall['strict_count']}, M={overall['moderate_count']}, "
            f"F={overall['fail_count']}, B={overall['black_count']})"))

        # Post-pass: enrich from structured Excel tables (£000s P&L, balance sheet)
        if tables:
            self._extract_from_excel_tables(criteria, tables, raw_text, log_entries)
            # Recompute with enriched criteria
            overall = self._compute_overall_assessment(criteria)
            research_gaps = self._build_research_gaps(criteria)

        handoff = {
            'deal_id': deal_id,
            'company_name': company_name,
            'deal_type_confirmed': classification.get('deal_type_hypothesis', 'ambiguous'),
            'criteria': criteria,
            'overall_assessment': overall,
            'research_gaps': research_gaps,
            'dscr_calculation': dscr_calc['details'],
            'human_loop_triggers': [],
            'log_entries': log_entries,
        }

        # Save handoff
        out_dir = self.base_dir / 'extracted' / deal_id
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / 'agent2_handoff.json'
        with open(out_path, 'w') as f:
            json.dump(handoff, f, indent=2)
        log_entries.append(self._log('INFO', f'agent2_handoff saved to {out_path}'))

        return handoff

    # ------------------------------------------------------------------
    # Structured Excel table extraction
    # ------------------------------------------------------------------

    def _extract_from_excel_tables(self, criteria: dict, tables: list, raw_text: str, log_entries: list):
        """Extract financial metrics directly from structured Excel tables (P&L, balance sheet)."""
        if not tables:
            return

        # Detect unit multiplier from table headers (£000s → 0.001, £m → 1.0)
        unit_mult = 1.0
        for table in tables:
            header_str = ' '.join(str(v) for v in table.get('header_row', []) if v).lower()
            if any(x in header_str for x in ['£000', '£0,000', '(£000', "'000", '000s']):
                unit_mult = 0.001
                log_entries.append(self._log('INFO', 'Excel units: £000s — multiplier 0.001'))
                break

        # Build flat label→value dict (last numeric column = most recent year)
        label_value = {}
        for table in tables:
            for row in table.get('data_rows', []):
                if not row or row[0] is None:
                    continue
                label = str(row[0]).strip().lower()
                if not label:
                    continue
                for cell in reversed(row[1:]):
                    try:
                        v = float(str(cell).replace(',', '').replace('£', '').replace('%', '').strip())
                        label_value[label] = v
                        break
                    except (ValueError, TypeError, AttributeError):
                        continue

        if not label_value:
            return
        log_entries.append(self._log('INFO', f'Excel label map: {len(label_value)} rows'))

        # ── Revenue ──────────────────────────────────────────────────
        if criteria.get('revenue_gbp', {}).get('satisfaction') == 'BLACK':
            for lbl in ['revenue', 'turnover', 'total revenue', 'net revenue', 'sales']:
                if lbl in label_value:
                    val_m = abs(label_value[lbl]) * unit_mult
                    crit = self._field_map.get('revenue_gbp', {})
                    sat, boundary = self._score_numeric_gbp(val_m, crit.get('thresholds', {}))
                    criteria['revenue_gbp'] = self._make_result(
                        'revenue_gbp', crit, f'£{val_m:.2f}m (table)',
                        val_m, sat, boundary,
                        f'Row "{lbl}": {label_value[lbl]} × {unit_mult} = £{val_m:.2f}m'
                    )
                    log_entries.append(self._log('INFO', f'revenue_gbp from table: £{val_m:.2f}m ({sat})'))
                    break

        # ── EBITDA (prefer adjusted) ──────────────────────────────────
        if criteria.get('ebitda_gbp', {}).get('satisfaction') == 'BLACK':
            for lbl in ['seller adjusted ebitda', 'adjusted ebitda', 'normalised ebitda',
                        'seller adjusted ebit', 'reported ebitda', 'ebitda']:
                # Use substring match to handle labels like "seller adjusted ebitda (fy2024)"
                matched_key = next((k for k in label_value if lbl in k), None)
                if matched_key:
                    lbl = matched_key
                if lbl in label_value:
                    val_m = abs(label_value[lbl]) * unit_mult
                    crit = self._field_map.get('ebitda_gbp', {})
                    sat, boundary = self._score_numeric_gbp(val_m, crit.get('thresholds', {}))
                    criteria['ebitda_gbp'] = self._make_result(
                        'ebitda_gbp', crit, f'£{val_m:.2f}m (table)',
                        val_m, sat, boundary,
                        f'Row "{lbl}": {label_value[lbl]} × {unit_mult} = £{val_m:.2f}m'
                    )
                    log_entries.append(self._log('INFO', f'ebitda_gbp from table: £{val_m:.2f}m ({sat})'))
                    break

        # ── Addbacks (reported vs adjusted gap) ──────────────────────
        if criteria.get('aggressive_addbacks', {}).get('satisfaction') == 'BLACK':
            def _fuzzy_get(lv, *keys):
                for k in keys:
                    direct = lv.get(k)
                    if direct is not None:
                        return direct
                    match = next((v for lbl, v in lv.items() if k in lbl), None)
                    if match is not None:
                        return match
                return None
            reported = _fuzzy_get(label_value, 'reported ebitda')
            adjusted = _fuzzy_get(label_value, 'seller adjusted ebitda', 'adjusted ebitda', 'seller adjusted ebit')
            if reported is not None and adjusted is not None and adjusted != 0:
                addback_amt = abs(adjusted - reported)
                addback_pct = (addback_amt / abs(adjusted)) * 100
                sat = 'FAIL' if addback_pct > 25 else ('MODERATE' if addback_pct > 10 else 'STRICT')
                crit = self._field_map.get('aggressive_addbacks', {})
                criteria['aggressive_addbacks'] = self._make_result(
                    'aggressive_addbacks', crit,
                    f'£{addback_amt * unit_mult * 1000:.0f}k addbacks ({addback_pct:.0f}% of adj EBITDA)',
                    addback_pct, sat, addback_pct > 20,
                    f'Reported: {reported}, Adjusted: {adjusted}, Gap: {addback_amt} ({addback_pct:.0f}%)'
                )
                log_entries.append(self._log('INFO', f'Addbacks: {addback_pct:.0f}% ({sat})'))

        # ── Working capital from balance sheet ────────────────────────
        if criteria.get('working_capital_intensity', {}).get('satisfaction') == 'BLACK':
            debtors = label_value.get('trade debtors') or label_value.get('debtors')
            rev_m = criteria.get('revenue_gbp', {}).get('numeric_value')
            if debtors and rev_m and rev_m > 0:
                debtor_days = (abs(debtors) * unit_mult) / rev_m * 365
                sat = 'STRICT' if debtor_days <= 45 else ('MODERATE' if debtor_days <= 75 else 'FAIL')
                crit = self._field_map.get('working_capital_intensity', {})
                creditors = label_value.get('trade creditors') or label_value.get('creditors')
                ev = f'Debtors: £{abs(debtors) * unit_mult:.2f}m → ~{debtor_days:.0f} debtor days'
                if creditors:
                    ev += f'; Creditors: £{abs(creditors) * unit_mult:.2f}m'
                criteria['working_capital_intensity'] = self._make_result(
                    'working_capital_intensity', crit,
                    f'~{debtor_days:.0f} debtor days', debtor_days, sat, 50 < debtor_days < 80, ev
                )
                log_entries.append(self._log('INFO', f'WC: {debtor_days:.0f} debtor days ({sat})'))

        # ── Entry multiple (derive from asking price in raw text / EBITDA) ──
        if criteria.get('entry_multiple', {}).get('satisfaction') == 'BLACK':
            ebitda_m = criteria.get('ebitda_gbp', {}).get('numeric_value')
            if ebitda_m:
                rm = re.search(r'£\s*(\d+(?:\.\d+)?)\s*m\s*[-–]\s*£\s*(\d+(?:\.\d+)?)\s*m',
                               raw_text, re.IGNORECASE)
                if rm:
                    ev_m = (float(rm.group(1)) + float(rm.group(2))) / 2
                    multiple = ev_m / ebitda_m
                    crit = self._field_map.get('entry_multiple', {})
                    sat, boundary = self._score_numeric_multiple(multiple, crit.get('thresholds', {}))
                    criteria['entry_multiple'] = self._make_result(
                        'entry_multiple', crit, f'{multiple:.1f}x (derived)',
                        multiple, sat, boundary,
                        f'EV midpoint £{ev_m:.1f}m / EBITDA £{ebitda_m:.2f}m = {multiple:.1f}x'
                    )
                    log_entries.append(self._log('INFO', f'Entry multiple: {multiple:.1f}x ({sat})'))

        # ── DSCR (recalculate with enriched EBITDA/EV) ───────────────
        if criteria.get('dscr_post_acquisition', {}).get('satisfaction') == 'BLACK':
            ebitda_m = criteria.get('ebitda_gbp', {}).get('numeric_value')
            rm = re.search(r'£\s*(\d+(?:\.\d+)?)\s*m\s*[-–]\s*£\s*(\d+(?:\.\d+)?)\s*m',
                           raw_text, re.IGNORECASE)
            ev_m = (float(rm.group(1)) + float(rm.group(2))) / 2 if rm else None
            if ebitda_m and ev_m:
                debt = ev_m * 0.50
                annual_ds = debt * 0.075 + debt / 5
                dscr = ebitda_m / annual_ds if annual_ds > 0 else 0
                crit = self._field_map.get('dscr_post_acquisition', {})
                sat, boundary = self._score_dscr(dscr, crit.get('thresholds', {}))
                criteria['dscr_post_acquisition'] = self._make_result(
                    'dscr_post_acquisition', crit, f'{dscr:.2f}x (derived)',
                    round(dscr, 2), sat, boundary,
                    f'EBITDA £{ebitda_m:.2f}m / debt service £{annual_ds:.3f}m = {dscr:.2f}x (50% LTV)'
                )
                log_entries.append(self._log('INFO', f'DSCR: {dscr:.2f}x ({sat})'))

        # ── Qualitative from Notes rows ───────────────────────────────
        qual_map = {
            'cashflow_predictability': ['billed quarterly in advance', 'maintenance contracts billed',
                                        'quarterly in advance'],
            'systems_maturity':        ['no formal budgeting', 'accounts handled externally',
                                        'no formal budget'],
            'founder_dependency_ops':  ['depot property owned personally by founder',
                                        'rent £10k/month', 'owned personally by founder'],
        }
        for fid, signals in qual_map.items():
            if criteria.get(fid, {}).get('satisfaction') == 'BLACK':
                crit = self._field_map.get(fid, {})
                result = self._extract_qualitative(crit, raw_text)
                if result.get('satisfaction') != 'BLACK':
                    criteria[fid] = result
                    log_entries.append(self._log('INFO', f'{fid} from notes: {result["satisfaction"]}'))

    # ------------------------------------------------------------------
    # Company name extraction
    # ------------------------------------------------------------------

    def _extract_company_name(self, companies_detected: list, raw_text: str) -> str:
        # Filter out broker/advisor names — target is typically Ltd/Limited entity
        BROKER_SIGNALS = ['corporate finance', 'advisory', 'capital', 'partners llp',
                          'hawksmoor', 'rothschild', 'lazard', 'deloitte', 'kpmg',
                          'pwc', 'ey ', 'ernst', 'grant thornton', 'prepared by']
        candidates = []
        for name in companies_detected:
            name_lower = name.lower()
            if not any(bs in name_lower for bs in BROKER_SIGNALS):
                candidates.append(name)

        if candidates:
            return candidates[0]
        if companies_detected:
            return companies_detected[-1]  # last resort — take last detected

        # Try "Project X" pattern (codename)
        m = re.search(r'Project\s+([A-Z][a-zA-Z]+)', raw_text)
        if m:
            return f'Project {m.group(1)}'
        return 'Unknown'

    # ------------------------------------------------------------------
    # Criterion dispatch
    # ------------------------------------------------------------------

    def _extract_criterion(self, criterion: dict, raw_text: str,
                            tables: list, log_entries: list) -> dict:
        fid = criterion['field_id']
        ctype = criterion.get('criterion_type', 'qualitative')

        if ctype == 'numeric_pct':
            return self._extract_numeric_pct(criterion, raw_text, tables)
        elif ctype == 'numeric_gbp':
            return self._extract_numeric_gbp(criterion, raw_text, tables)
        elif ctype == 'numeric_multiple':
            return self._extract_numeric_multiple(criterion, raw_text, tables)
        elif ctype == 'qualitative':
            return self._extract_qualitative(criterion, raw_text)
        elif ctype == 'constraint':
            return self._extract_constraint(criterion, raw_text)
        else:
            return self._make_black(fid, criterion, 'Unknown criterion type')

    # ------------------------------------------------------------------
    # Numeric percentage extraction
    # ------------------------------------------------------------------

    def _extract_numeric_pct(self, criterion: dict, raw_text: str, tables: list) -> dict:
        fid = criterion['field_id']
        hints = criterion.get('extraction_hints', {})
        keywords = hints.get('keywords', [])
        patterns = hints.get('regex_patterns', [])

        # Try regex patterns near keywords
        value, numeric, evidence = self._extract_pct_near_keywords(
            raw_text, keywords, patterns
        )

        # Fallback: check tables
        if numeric is None:
            value, numeric, evidence = self._search_tables_pct(criterion, tables)

        if numeric is None:
            return self._make_black(fid, criterion, 'No percentage found in source')

        satisfaction, boundary = self._score_numeric_pct(numeric, criterion['thresholds'])
        return self._make_result(fid, criterion, value, numeric, satisfaction, boundary, evidence)

    def _extract_pct_near_keywords(self, text: str, keywords: list,
                                    patterns: list, window: int = 300):
        text_lower = text.lower()
        for kw in keywords:
            idx = text_lower.find(kw.lower())
            while idx != -1:
                segment = text[max(0, idx - 50): idx + window]
                # Try supplied patterns first
                for pat in patterns:
                    m = re.search(pat, segment, re.IGNORECASE)
                    if m:
                        raw_val = m.group(0)
                        try:
                            num = float(m.group(1).replace(',', ''))
                        except (IndexError, ValueError):
                            num = None
                        evidence = f"Near '{kw}': ...{segment[:150].strip()}..."
                        if num is not None:
                            return raw_val, num, evidence
                # Generic pct pattern
                m = re.search(r'(\d+(?:\.\d+)?)\s*%', segment)
                if m:
                    raw_val = m.group(0)
                    num = float(m.group(1))
                    evidence = f"Near '{kw}': ...{segment[:150].strip()}..."
                    return raw_val, num, evidence
                idx = text_lower.find(kw.lower(), idx + 1)
        return None, None, ''

    def _search_tables_pct(self, criterion: dict, tables: list):
        label_lower = criterion['label'].lower()
        for table in tables:
            headers = [h.lower() for h in table.get('header_row', [])]
            for hi, hdr in enumerate(headers):
                if any(kw in hdr for kw in ['recurring', 'churn', 'concentration', label_lower]):
                    for row in table.get('data_rows', []):
                        if hi < len(row) and row[hi]:
                            m = re.search(r'(\d+(?:\.\d+)?)\s*%', str(row[hi]))
                            if m:
                                num = float(m.group(1))
                                return m.group(0), num, f'Table "{table.get("source_file", "")}"'
        return None, None, ''

    def _score_numeric_pct(self, value: float, thresholds: dict):
        if 'STRICT' in thresholds:
            st = thresholds['STRICT']
            if 'numeric_min' in st and 'numeric_max' not in st and value > st['numeric_min']:
                boundary = abs(value - st['numeric_min']) < 5
                return 'STRICT', boundary
            if 'numeric_max' in st and 'numeric_min' not in st and value <= st['numeric_max']:
                boundary = abs(value - st['numeric_max']) < 5
                return 'STRICT', boundary
            if 'numeric_min' in st and 'numeric_max' in st:
                if st['numeric_min'] <= value <= st['numeric_max']:
                    return 'STRICT', False

        if 'MODERATE' in thresholds:
            mo = thresholds['MODERATE']
            if 'numeric_min' in mo and 'numeric_max' in mo:
                if mo['numeric_min'] <= value <= mo['numeric_max']:
                    boundary = (abs(value - mo['numeric_min']) < 3 or
                                abs(value - mo['numeric_max']) < 3)
                    return 'MODERATE', boundary

        return 'FAIL', False

    # ------------------------------------------------------------------
    # Numeric GBP extraction
    # ------------------------------------------------------------------

    def _extract_numeric_gbp(self, criterion: dict, raw_text: str, tables: list) -> dict:
        fid = criterion['field_id']
        hints = criterion.get('extraction_hints', {})
        keywords = hints.get('keywords', [])

        value, numeric, evidence = self._extract_gbp_near_keywords(raw_text, keywords)

        if numeric is None:
            value, numeric, evidence = self._search_tables_gbp(criterion, tables)

        if numeric is None and fid == 'working_capital_intensity':
            # Try to derive from debtors/creditors/cash signals
            wc_signals = [
                (r'trade\s*debtors[^£\n]{0,20}£\s*(\d+(?:\.\d+)?)\s*m', 'debtors'),
                (r'debtors[^£\n]{0,20}~?£\s*(\d+(?:\.\d+)?)\s*m', 'debtors'),
            ]
            for pat, label in wc_signals:
                m_wc = re.search(pat, raw_text, re.IGNORECASE)
                if m_wc:
                    val_m = float(m_wc.group(1))
                    evidence = f"Trade {label} ~£{val_m}m present — indicates working capital requirement"
                    # >£1m debtors on £6-8m revenue = moderate WC intensity
                    satisfaction = 'MODERATE' if val_m < 1.5 else 'FAIL'
                    return self._make_result(fid, criterion, f'£{val_m}m debtors (derived)',
                                            val_m, satisfaction, False, evidence)

        if numeric is None:
            return self._make_black(fid, criterion, 'No GBP value found in source')

        satisfaction, boundary = self._score_numeric_gbp(numeric, criterion['thresholds'])
        return self._make_result(fid, criterion, value, numeric, satisfaction, boundary, evidence)

    def _extract_gbp_near_keywords(self, text: str, keywords: list, window: int = 250):
        GBP_PATTERNS = [
            (r'£\s*(\d+(?:\.\d+)?)\s*m(?:illion)?', 1.0),
            (r'£\s*(\d+(?:,\d+)?)\s*k', 0.001),
            (r'(\d+(?:\.\d+)?)\s*million\s*(?:GBP|gbp|pounds)', 1.0),
        ]
        text_lower = text.lower()
        for kw in keywords:
            idx = text_lower.find(kw.lower())
            while idx != -1:
                segment = text[max(0, idx - 30): idx + window]
                for pat, multiplier in GBP_PATTERNS:
                    m = re.search(pat, segment, re.IGNORECASE)
                    if m:
                        raw_val = m.group(0)
                        num = float(m.group(1).replace(',', '')) * multiplier
                        evidence = f"Near '{kw}': ...{segment[:150].strip()}..."
                        return raw_val, num, evidence
                idx = text_lower.find(kw.lower(), idx + 1)
        return None, None, ''

    def _search_tables_gbp(self, criterion: dict, tables: list):
        fid = criterion['field_id']
        label_lower = criterion['label'].lower().replace(' (£)', '').replace('(£)', '')
        search_terms = ['revenue', 'ebitda', 'ev', 'enterprise value'] if 'ebitda' in fid else ['revenue', 'turnover']
        if 'ebitda' in fid:
            search_terms = ['ebitda']
        elif 'revenue' in fid:
            search_terms = ['revenue', 'turnover']
        for table in tables:
            for row in table.get('data_rows', []):
                for ci, cell in enumerate(row):
                    cell_str = str(cell).lower()
                    if any(t in cell_str for t in search_terms):
                        # Look at adjacent cells for a number
                        for adj_cell in row:
                            adj_str = str(adj_cell)
                            m = re.search(r'£?\s*(\d+(?:\.\d+)?)\s*m', adj_str, re.IGNORECASE)
                            if m and adj_str != str(cell):
                                num = float(m.group(1))
                                return adj_str, num, f'Table "{table.get("source_file", "")}"'
        return None, None, ''

    def _score_numeric_gbp(self, value_m: float, thresholds: dict):
        st = thresholds.get('STRICT', {})
        mo = thresholds.get('MODERATE', {})

        # Check STRICT band
        if 'numeric_min' in st and 'numeric_max' in st:
            if st['numeric_min'] <= value_m <= st['numeric_max']:
                boundary = (abs(value_m - st['numeric_min']) < 0.5 or
                            abs(value_m - st['numeric_max']) < 0.5)
                return 'STRICT', boundary

        # Check MODERATE bands
        if 'bands' in mo:
            for band in mo['bands']:
                if band['min'] <= value_m <= band['max']:
                    return 'MODERATE', True
        elif 'numeric_min' in mo and 'numeric_max' in mo:
            if mo['numeric_min'] <= value_m <= mo['numeric_max']:
                return 'MODERATE', True

        return 'FAIL', False

    # ------------------------------------------------------------------
    # Numeric multiple extraction
    # ------------------------------------------------------------------

    def _extract_numeric_multiple(self, criterion: dict, raw_text: str, tables: list) -> dict:
        fid = criterion['field_id']
        hints = criterion.get('extraction_hints', {})
        patterns = hints.get('regex_patterns', [])

        for pat in patterns:
            m = re.search(pat, raw_text, re.IGNORECASE)
            if m:
                try:
                    num = float(m.group(1))
                    evidence = f"Pattern match: '{m.group(0)}'"
                    satisfaction, boundary = self._score_numeric_multiple(
                        num, criterion['thresholds']
                    )
                    return self._make_result(
                        fid, criterion, m.group(0), num, satisfaction, boundary, evidence
                    )
                except (IndexError, ValueError):
                    pass

        # Fallback: derive from asking price range / EBITDA
        # Look for "£X.Xm-£Y.Ym" or "£X.Xm to £Y.Ym" near asking/price/offer keywords
        asking_patterns = [
            r'asking\s*price[^£\n]{0,80}£\s*(\d+(?:\.\d+)?)\s*m',
            r'£\s*(\d+(?:\.\d+)?)\s*m[^\n]{0,40}(?:for the trading|for the business|ev)',
            r'expectation[^£\n]{0,80}£\s*(\d+(?:\.\d+)?)\s*m',
            r'valuation[^£\n]{0,80}£\s*(\d+(?:\.\d+)?)\s*m',
            r'guide price[^£\n]{0,80}£\s*(\d+(?:\.\d+)?)\s*m',
        ]
        # Also look for midpoint of range: "£6.5m-£7.0m"
        range_pat = r'£\s*(\d+(?:\.\d+)?)\s*m\s*[-–]\s*£\s*(\d+(?:\.\d+)?)\s*m'
        rm = re.search(range_pat, raw_text, re.IGNORECASE)
        if rm:
            low, high = float(rm.group(1)), float(rm.group(2))
            # Only treat as EV if in plausible range vs revenue
            ev_m = (low + high) / 2
            evidence = f"Derived from asking price range: £{low}m-£{high}m, midpoint £{ev_m:.1f}m"
        else:
            ev_m = None
            evidence = ''
            for pat in asking_patterns:
                m = re.search(pat, raw_text, re.IGNORECASE)
                if m:
                    ev_m = float(m.group(1))
                    evidence = f"Derived from asking price: £{ev_m}m"
                    break

        if ev_m:
            # We need EBITDA to compute multiple — try extracting it directly
            ebitda_patterns = [
                r'adjusted\s*ebitda[^£\n]{0,40}£\s*(\d+(?:\.\d+)?)\s*m',
                r'ebitda[^£\n]{0,40}£\s*(\d+(?:\.\d+)?)\s*m',
                r'£\s*(\d+(?:\.\d+)?)\s*m\s*(?:adjusted\s*)?ebitda',
            ]
            ebitda_m = None
            for pat in ebitda_patterns:
                m = re.search(pat, raw_text, re.IGNORECASE)
                if m:
                    ebitda_m = float(m.group(1))
                    break
            if ebitda_m and ebitda_m > 0:
                multiple = ev_m / ebitda_m
                evidence += f" / EBITDA £{ebitda_m}m = {multiple:.1f}x"
                satisfaction, boundary = self._score_numeric_multiple(
                    multiple, criterion['thresholds']
                )
                return self._make_result(
                    fid, criterion, f'{multiple:.1f}x (derived)', multiple,
                    satisfaction, boundary, evidence
                )

        return self._make_black(fid, criterion, 'Entry multiple not stated in source')

    def _score_numeric_multiple(self, value: float, thresholds: dict):
        st = thresholds.get('STRICT', {})
        mo = thresholds.get('MODERATE', {})

        if 'numeric_max' in st and value <= st['numeric_max']:
            boundary = abs(value - st['numeric_max']) < 0.5
            return 'STRICT', boundary
        if 'numeric_min' in mo and 'numeric_max' in mo:
            if mo['numeric_min'] <= value <= mo['numeric_max']:
                return 'MODERATE', True
        return 'FAIL', False

    # ------------------------------------------------------------------
    # Qualitative extraction
    # ------------------------------------------------------------------

    def _extract_qualitative(self, criterion: dict, raw_text: str) -> dict:
        fid = criterion['field_id']
        signal_map = criterion.get('signal_map', {})
        text_lower = raw_text.lower()

        best_satisfaction = None
        best_signal = None
        best_evidence = ''

        for satisfaction_level in ['STRICT', 'MODERATE', 'FAIL']:
            signals = signal_map.get(satisfaction_level, [])
            for signal in signals:
                idx = text_lower.find(signal.lower())
                if idx != -1:
                    start = max(0, idx - 60)
                    end = min(len(raw_text), idx + len(signal) + 100)
                    context = raw_text[start:end].strip()
                    if best_satisfaction is None:
                        best_satisfaction = satisfaction_level
                        best_signal = signal
                        best_evidence = f"Signal '{signal}': ...{context}..."

        if best_satisfaction is None:
            return self._make_black(fid, criterion, 'No qualifying signal found in source')

        return self._make_result(
            fid, criterion,
            extracted_value=best_signal,
            numeric_value=None,
            satisfaction=best_satisfaction,
            boundary=False,
            evidence=best_evidence,
        )

    # ------------------------------------------------------------------
    # Constraint extraction
    # ------------------------------------------------------------------

    def _extract_constraint(self, criterion: dict, raw_text: str) -> dict:
        fid = criterion['field_id']
        signal_map = criterion.get('signal_map', {})
        text_lower = raw_text.lower()

        fail_signals = signal_map.get('FAIL', [])
        pass_signals = signal_map.get('PASS', [])

        has_fail = any(s.lower() in text_lower for s in fail_signals)
        has_pass = any(s.lower() in text_lower for s in pass_signals)

        if has_fail:
            found = next(s for s in fail_signals if s.lower() in text_lower)
            return self._make_result(
                fid, criterion, found, None, 'FAIL', False,
                f"FAIL signal found: '{found}'"
            )
        elif has_pass:
            found = next(s for s in pass_signals if s.lower() in text_lower)
            return self._make_result(
                fid, criterion, found, None, 'STRICT', False,
                f"PASS signal found: '{found}'"
            )
        return self._make_black(fid, criterion, 'No geographic/constraint signals found')

    # ------------------------------------------------------------------
    # DSCR calculation
    # ------------------------------------------------------------------

    def _calculate_dscr(self, criteria: dict, raw_text: str, log_entries: list) -> dict:
        fid = 'dscr_post_acquisition'
        criterion = self._field_map[fid]
        assumptions = criterion.get('standard_assumptions', {
            'ltv_pct': 0.50,
            'interest_rate': 0.075,
            'amortisation_years': 5,
        })

        ebitda_result = criteria.get('ebitda_gbp', {})
        ebitda_m = ebitda_result.get('numeric_value')

        # Try to extract EV from raw text
        ev_m = self._extract_ev(raw_text)

        assumption_used = False
        dscr_value = None
        calc_detail = {
            'ebitda_m': ebitda_m,
            'ev_m': ev_m,
            'ltv_pct': assumptions['ltv_pct'],
            'interest_rate': assumptions['interest_rate'],
            'amortisation_years': assumptions['amortisation_years'],
            'debt_m': None,
            'annual_interest_m': None,
            'annual_principal_m': None,
            'annual_debt_service_m': None,
            'dscr': None,
            'assumption_used': assumption_used,
        }

        if ebitda_m and ev_m:
            debt = ev_m * assumptions['ltv_pct']
            annual_interest = debt * assumptions['interest_rate']
            annual_principal = debt / assumptions['amortisation_years']
            annual_debt_service = annual_interest + annual_principal
            if annual_debt_service > 0:
                dscr_value = ebitda_m / annual_debt_service
            calc_detail.update({
                'debt_m': round(debt, 3),
                'annual_interest_m': round(annual_interest, 3),
                'annual_principal_m': round(annual_principal, 3),
                'annual_debt_service_m': round(annual_debt_service, 3),
                'dscr': round(dscr_value, 2) if dscr_value else None,
                'assumption_used': True,  # Standard LTV/rate assumptions used
            })
            log_entries.append(self._log('INFO',
                f'DSCR calculated: {round(dscr_value, 2):.2f}x '
                f'(EBITDA={ebitda_m}m, EV={ev_m}m, '
                f'LTV={assumptions["ltv_pct"]*100}%, '
                f'Rate={assumptions["interest_rate"]*100}%)'))
        else:
            assumption_used = True
            calc_detail['assumption_used'] = True
            log_entries.append(self._log('WARNING',
                'DSCR cannot be computed — EBITDA or EV missing'))
            criterion_result = self._make_black(
                fid, criterion,
                '(Assumption) DSCR cannot be calculated — EBITDA or EV missing'
            )
            return {'criterion_result': criterion_result, 'details': calc_detail}

        satisfaction, boundary = self._score_dscr(dscr_value, criterion['thresholds'])
        note = f'(Assumption) Standard leverage: {assumptions["ltv_pct"]*100:.0f}% LTV, {assumptions["interest_rate"]*100:.1f}% interest, {assumptions["amortisation_years"]}yr amortisation'
        criterion_result = self._make_result(
            fid, criterion,
            extracted_value=f'{dscr_value:.2f}x',
            numeric_value=round(dscr_value, 2),
            satisfaction=satisfaction,
            boundary=boundary,
            evidence=f'Computed: EBITDA £{ebitda_m}m / debt service £{calc_detail["annual_debt_service_m"]}m. {note}',
        )
        criterion_result['qualitative_notes'] = note

        return {'criterion_result': criterion_result, 'details': calc_detail}

    def _extract_ev(self, raw_text: str) -> float:
        EV_PATTERNS = [
            r'enterprise\s*value[^£\n]{0,60}£\s*(\d+(?:\.\d+)?)\s*m',
            r'asking\s*price[^£\n]{0,60}£\s*(\d+(?:\.\d+)?)\s*m',
            r'ev[^£\n]{0,60}£\s*(\d+(?:\.\d+)?)\s*m',
            r'£\s*(\d+(?:\.\d+)?)\s*m[^£\n]{0,60}(?:ev|enterprise value|asking price)',
            r'valuation[^£\n]{0,60}£\s*(\d+(?:\.\d+)?)\s*m',
        ]
        for pat in EV_PATTERNS:
            m = re.search(pat, raw_text, re.IGNORECASE)
            if m:
                return float(m.group(1))
        return None

    def _score_dscr(self, value: float, thresholds: dict):
        st = thresholds.get('STRICT', {})
        mo = thresholds.get('MODERATE', {})
        if 'numeric_min' in st and value >= st['numeric_min']:
            boundary = abs(value - st['numeric_min']) < 0.1
            return 'STRICT', boundary
        if 'numeric_min' in mo and 'numeric_max' in mo:
            if mo['numeric_min'] <= value <= mo['numeric_max']:
                return 'MODERATE', True
        return 'FAIL', False

    # ------------------------------------------------------------------
    # Overall assessment
    # ------------------------------------------------------------------

    def _compute_overall_assessment(self, criteria: dict) -> dict:
        counts = {'STRICT': 0, 'MODERATE': 0, 'FAIL': 0, 'BLACK': 0}
        critical_fails = []

        for fid, result in criteria.items():
            sat = result.get('satisfaction', 'BLACK')
            if sat in counts:
                counts[sat] += 1
            else:
                counts['BLACK'] += 1
            if sat == 'FAIL' and fid in self._critical_fields:
                critical_fails.append(fid)

        scored = counts['STRICT'] + counts['MODERATE'] + counts['FAIL']
        total = scored + counts['BLACK']
        confidence_pct = (scored / total * 100) if total > 0 else 0.0

        # Verdict logic
        if counts['BLACK'] > 8:
            verdict = 'INSUFFICIENT DATA'
        elif len(critical_fails) > 0 or counts['FAIL'] >= 5:
            verdict = 'LIKELY FAIL'
        elif counts['FAIL'] <= 2 and not critical_fails:
            if counts['STRICT'] >= scored * 0.5:
                verdict = 'PROCEED'
            else:
                verdict = 'PROCEED WITH CAUTION'
        else:
            verdict = 'PROCEED WITH CAUTION'

        return {
            'strict_count': counts['STRICT'],
            'moderate_count': counts['MODERATE'],
            'fail_count': counts['FAIL'],
            'black_count': counts['BLACK'],
            'scored_count': scored,
            'total_criteria': total,
            'preliminary_verdict': verdict,
            'critical_fails': critical_fails,
            'confidence_pct': round(confidence_pct, 1),
        }

    # ------------------------------------------------------------------
    # Research gaps
    # ------------------------------------------------------------------

    def _build_research_gaps(self, criteria: dict) -> list:
        gaps = []
        priority_map = {
            'revenue_gbp': 'HIGH',
            'ebitda_gbp': 'HIGH',
            'entry_multiple': 'HIGH',
            'dscr_post_acquisition': 'HIGH',
            'customer_concentration': 'HIGH',
            'single_contract_dependency': 'HIGH',
            'churn_rate': 'MEDIUM',
            'recurring_revenue_pct': 'MEDIUM',
            'working_capital_intensity': 'MEDIUM',
            'cashflow_predictability': 'MEDIUM',
        }
        for fid, result in criteria.items():
            if result.get('satisfaction') == 'BLACK':
                priority = priority_map.get(fid, 'LOW')
                criterion_info = self._field_map.get(fid, {})
                gaps.append({
                    'field_id': fid,
                    'label': criterion_info.get('label', fid),
                    'description': f'{criterion_info.get("label", fid)} not found in source material',
                    'priority': priority,
                    'category': criterion_info.get('category', ''),
                })
        # Sort by priority
        priority_order = {'HIGH': 0, 'MEDIUM': 1, 'LOW': 2}
        gaps.sort(key=lambda g: priority_order.get(g['priority'], 3))
        return gaps

    # ------------------------------------------------------------------
    # Result builders
    # ------------------------------------------------------------------

    def _make_result(self, fid: str, criterion: dict, extracted_value,
                     numeric_value, satisfaction: str, boundary: bool,
                     evidence: str, qualitative_notes: str = '') -> dict:
        return {
            'field_id': fid,
            'label': criterion.get('label', fid),
            'category': criterion.get('category', ''),
            'extracted_value': extracted_value,
            'numeric_value': numeric_value,
            'satisfaction': satisfaction,
            'boundary': boundary,
            'evidence': evidence,
            'qualitative_notes': qualitative_notes,
            'extraction_method': 'regex_keyword',
        }

    def _make_black(self, fid: str, criterion: dict, reason: str) -> dict:
        return {
            'field_id': fid,
            'label': criterion.get('label', fid),
            'category': criterion.get('category', ''),
            'extracted_value': None,
            'numeric_value': None,
            'satisfaction': 'BLACK',
            'boundary': False,
            'evidence': reason,
            'qualitative_notes': '',
            'extraction_method': 'not_found',
        }

    # ------------------------------------------------------------------
    # Schema loading
    # ------------------------------------------------------------------

    def _load_schema(self) -> dict:
        schema_path = self.base_dir / 'config' / 'investment_criteria_schema.json'
        with open(schema_path) as f:
            return json.load(f)

    @staticmethod
    def _log(severity: str, action: str, detail: str = '') -> dict:
        return {
            'timestamp': datetime.datetime.utcnow().isoformat() + 'Z',
            'agent': 'agent2a',
            'action': action,
            'detail': detail,
            'severity': severity,
            'human_input_required': False,
            'human_input_received': None,
        }
