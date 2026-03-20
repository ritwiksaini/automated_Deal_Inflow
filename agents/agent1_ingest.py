"""
Agent 1 — File Ingestion & Routing

Validates, reads, and classifies deal documents. Returns a structured
agent1_handoff dict that drives all downstream agents.
"""

import csv
import datetime
import email as email_lib
import json
import os
import re
import uuid
from pathlib import Path


ACQUISITION_SIGNALS = [
    "acquisition", "sale process", "exit", "earn-out", "earnout",
    "vendor", "buyer", "enterprise value", "asking price", "ebitda multiple",
    "ev/ebitda", "share purchase", "asset purchase", "100% acquisition",
    "management buyout", "mbo", "mbi", "lbo", "private equity",
    "full exit", "full sale", "information memorandum", "cim",
    "offering memorandum",
]

INVESTMENT_SIGNALS = [
    "investment round", "raise", "series a", "series b", "series c",
    "seed round", "equity stake", "minority stake", "minority investment",
    "growth capital", "pre-money", "post-money", "dilution", "cap table",
    "shareholder agreement", "term sheet", "investor", "lead investor",
    "vc ", "venture capital", "angel investor",
]

COMPANY_PATTERN = re.compile(
    r'\b([A-Z][A-Za-z0-9 &\-\'\.]+(?:Limited|Ltd|PLC|plc|LLP|GmbH|Inc|Corp|LLC|BV|NV)\.?)\b'
)

GEOGRAPHY_SIGNALS = {
    "UK": ["uk ", "united kingdom", "england", "scotland", "wales", "birmingham",
           "london", "manchester", "leeds", "bristol", "+44", "£", "gbp",
           "uk-based", "great britain"],
    "EU": ["european union", "eu-based", "germany", "france", "netherlands",
           "spain", "italy", "sweden", "denmark", "gmbh", "bv", "nv",
           "€", "eur", "+49", "+31", "+33"],
}

CURRENCY_SIGNALS = {
    "GBP": ["£", "gbp", "sterling"],
    "EUR": ["€", "eur", "euro"],
}

MAGIC_BYTES = {
    b'%PDF': 'pdf',
    b'PK\x03\x04': 'xlsx_or_docx',
    b'\xd0\xcf\x11\xe0': 'legacy_office',
}

EXTENSION_MAP = {
    '.pdf': 'pdf',
    '.xlsx': 'excel',
    '.xls': 'excel',
    '.csv': 'csv',
    '.eml': 'email',
    '.msg': 'email',
    '.md': 'markdown',
    '.txt': 'text',
    '.docx': 'docx',
    '.doc': 'doc',
}


class Agent1Ingestor:
    def __init__(self, base_dir: str):
        self.base_dir = Path(base_dir)

    def run(self, file_paths: list, deal_id: str, run_id: str) -> dict:
        timestamp = datetime.datetime.utcnow().isoformat() + 'Z'
        log_entries = []
        source_files = []
        all_raw_text = []
        all_tables = []
        all_email_metadata = {}
        all_attachments = []

        for fp in file_paths:
            file_result = self._process_file(fp, log_entries)
            source_files.append(file_result)
            if file_result.get('raw_text'):
                all_raw_text.append(file_result['raw_text'])
            all_tables.extend(file_result.get('tables', []))
            if file_result.get('email_metadata'):
                all_email_metadata.update(file_result['email_metadata'])
            all_attachments.extend(file_result.get('attachments', []))

        combined_text = '\n\n'.join(all_raw_text)
        classification = self._classify(combined_text, all_tables, log_entries)

        # Determine if multi-deal
        classification['multi_deal_flag'] = len(classification['companies_detected']) > 3

        handoff = {
            'deal_id': deal_id,
            'ingestion_id': deal_id,
            'timestamp': timestamp,
            'source_files': source_files,
            'extracted_content': {
                'raw_text': combined_text,
                'tables': all_tables,
                'email_metadata': all_email_metadata,
                'attachments': all_attachments,
            },
            'classification': classification,
            'human_loop_triggers': [],
            'log_entries': log_entries,
            'agent1_processing_notes': self._build_notes(source_files, classification),
        }

        # HITL trigger if deal type ambiguous
        if classification['deal_type_hypothesis'] == 'ambiguous':
            handoff['human_loop_triggers'].append({
                'trigger_id': 'HITL-001',
                'type': 'AMBIGUOUS_DEAL_TYPE',
                'source_agent': 'agent1',
                'severity': 'BLOCKING',
                'question': 'Cannot determine deal type. Which IC template should be used?',
                'options': {'A': 'Acquisition memo', 'B': 'Investment memo'},
                'default': 'A',
            })
            log_entries.append(self._log('WARNING', 'HITL trigger raised: ambiguous deal type'))

        # Save handoff
        out_dir = self.base_dir / 'extracted' / deal_id
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / 'agent1_handoff.json'
        with open(out_path, 'w') as f:
            json.dump(handoff, f, indent=2)
        log_entries.append(self._log('INFO', f'agent1_handoff saved to {out_path}'))

        return handoff

    # ------------------------------------------------------------------
    # File processing
    # ------------------------------------------------------------------

    def _process_file(self, file_path: str, log_entries: list) -> dict:
        p = Path(file_path)
        result = {
            'path': str(p.resolve()),
            'filename': p.name,
            'size_bytes': 0,
            'file_type': 'unknown',
            'extraction_method': 'none',
            'extraction_success': False,
            'extraction_error': None,
            'raw_text': '',
            'tables': [],
            'email_metadata': None,
            'attachments': [],
        }

        if not p.exists():
            result['extraction_error'] = f'File not found: {file_path}'
            log_entries.append(self._log('CRITICAL', f'File not found: {file_path}'))
            return result

        result['size_bytes'] = p.stat().st_size
        file_type = self._detect_type(p)
        result['file_type'] = file_type

        try:
            if file_type == 'pdf':
                text = self._extract_pdf(p, log_entries)
                result['raw_text'] = text
                result['extraction_method'] = 'pdf_extraction'
                result['extraction_success'] = bool(text)
            elif file_type in ('excel', 'csv'):
                text, tables = self._extract_tabular(p, file_type, log_entries)
                result['raw_text'] = text
                result['tables'] = tables
                result['extraction_method'] = 'tabular_extraction'
                result['extraction_success'] = True
            elif file_type == 'email':
                text, meta, attachments = self._extract_email(p, log_entries)
                result['raw_text'] = text
                result['email_metadata'] = meta
                result['attachments'] = attachments
                result['extraction_method'] = 'email_extraction'
                result['extraction_success'] = True
            elif file_type in ('markdown', 'text'):
                text, tables = self._extract_markdown(p, log_entries)
                result['raw_text'] = text
                result['tables'] = tables
                result['extraction_method'] = 'text_extraction'
                result['extraction_success'] = True
            else:
                # Fallback: try reading as text
                try:
                    result['raw_text'] = p.read_text(errors='replace')
                    result['extraction_method'] = 'plaintext_fallback'
                    result['extraction_success'] = True
                except Exception as e:
                    result['extraction_error'] = str(e)
        except Exception as e:
            result['extraction_error'] = str(e)
            log_entries.append(self._log('WARNING', f'Extraction error for {p.name}: {e}'))

        log_entries.append(self._log('INFO',
            f'Processed {p.name} as {file_type} — {len(result.get("raw_text",""))} chars extracted'))
        return result

    def _detect_type(self, path: Path) -> str:
        ext = path.suffix.lower()
        ext_type = EXTENSION_MAP.get(ext)
        # Verify with magic bytes
        try:
            with open(path, 'rb') as f:
                header = f.read(8)
            for magic, magic_type in MAGIC_BYTES.items():
                if header.startswith(magic):
                    if magic_type == 'xlsx_or_docx':
                        return 'excel' if ext == '.xlsx' else 'docx'
                    return magic_type
        except Exception:
            pass
        return ext_type or 'unknown'

    def _extract_pdf(self, path: Path, log_entries: list) -> str:
        # Try pdfplumber first, then PyPDF2, then raw bytes
        try:
            import pdfplumber
            text_parts = []
            with pdfplumber.open(path) as pdf:
                for page in pdf.pages:
                    t = page.extract_text()
                    if t:
                        text_parts.append(t)
            log_entries.append(self._log('INFO', f'PDF extracted via pdfplumber: {path.name}'))
            return '\n'.join(text_parts)
        except ImportError:
            pass
        except Exception as e:
            log_entries.append(self._log('WARNING', f'pdfplumber failed: {e}'))

        try:
            import PyPDF2
            text_parts = []
            with open(path, 'rb') as f:
                reader = PyPDF2.PdfReader(f)
                for page in reader.pages:
                    t = page.extract_text()
                    if t:
                        text_parts.append(t)
            log_entries.append(self._log('INFO', f'PDF extracted via PyPDF2: {path.name}'))
            return '\n'.join(text_parts)
        except ImportError:
            pass
        except Exception as e:
            log_entries.append(self._log('WARNING', f'PyPDF2 failed: {e}'))

        # Raw bytes fallback
        log_entries.append(self._log('WARNING',
            f'No PDF library available — using raw byte extraction for {path.name}'))
        try:
            raw = path.read_bytes()
            # Extract text between BT and ET markers
            matches = re.findall(b'BT(.+?)ET', raw, re.DOTALL)
            chars = []
            for m in matches:
                for tok in re.findall(rb'\((.*?)\)', m):
                    try:
                        chars.append(tok.decode('latin-1', errors='replace'))
                    except Exception:
                        pass
            return ' '.join(chars)
        except Exception as e:
            log_entries.append(self._log('WARNING', f'Raw PDF extraction failed: {e}'))
            return ''

    def _extract_tabular(self, path: Path, file_type: str, log_entries: list):
        text_parts = []
        tables = []
        if file_type == 'csv':
            with open(path, newline='', encoding='utf-8', errors='replace') as f:
                reader = csv.reader(f)
                rows = list(reader)
            if rows:
                header = rows[0]
                data = rows[1:]
                tables.append({
                    'header_row': header,
                    'data_rows': data,
                    'source_file': path.name,
                    'table_index': 0,
                })
                for row in rows:
                    text_parts.append('\t'.join(row))
        else:
            try:
                import openpyxl
                wb = openpyxl.load_workbook(path, data_only=True)
                for sheet_idx, ws in enumerate(wb.worksheets):
                    rows = []
                    for row in ws.iter_rows(values_only=True):
                        row_vals = [str(c) if c is not None else '' for c in row]
                        rows.append(row_vals)
                        text_parts.append('\t'.join(row_vals))
                    if rows:
                        tables.append({
                            'header_row': rows[0] if rows else [],
                            'data_rows': rows[1:] if len(rows) > 1 else [],
                            'source_file': path.name,
                            'table_index': sheet_idx,
                        })
            except Exception as e:
                log_entries.append(self._log('WARNING', f'Excel extraction error: {e}'))

        return '\n'.join(text_parts), tables

    def _extract_email(self, path: Path, log_entries: list):
        raw = path.read_bytes()
        msg = email_lib.message_from_bytes(raw)
        meta = {
            'from': msg.get('From', ''),
            'to': msg.get('To', ''),
            'subject': msg.get('Subject', ''),
            'date': msg.get('Date', ''),
        }
        text_parts = []
        attachments = []
        for part in msg.walk():
            ct = part.get_content_type()
            cd = str(part.get('Content-Disposition', ''))
            if ct == 'text/plain' and 'attachment' not in cd:
                payload = part.get_payload(decode=True)
                if payload:
                    text_parts.append(payload.decode('utf-8', errors='replace'))
            elif ct == 'text/html' and 'attachment' not in cd:
                payload = part.get_payload(decode=True)
                if payload:
                    html = payload.decode('utf-8', errors='replace')
                    # Strip tags
                    text_parts.append(re.sub(r'<[^>]+>', ' ', html))
            elif 'attachment' in cd:
                fname = part.get_filename()
                if fname:
                    attachments.append({'filename': fname, 'content_type': ct})
        return '\n'.join(text_parts), meta, attachments

    def _extract_markdown(self, path: Path, log_entries: list):
        text = path.read_text(encoding='utf-8', errors='replace')
        tables = self._parse_md_tables(text, path.name)
        return text, tables

    def _parse_md_tables(self, text: str, source_file: str) -> list:
        tables = []
        lines = text.split('\n')
        i = 0
        table_idx = 0
        while i < len(lines):
            line = lines[i].strip()
            if line.startswith('|') and line.endswith('|'):
                # Possible table start
                header_cells = [c.strip() for c in line[1:-1].split('|')]
                # Check next line is separator
                if i + 1 < len(lines):
                    sep = lines[i + 1].strip()
                    if re.match(r'^\|[-|\s:]+\|$', sep):
                        data_rows = []
                        j = i + 2
                        while j < len(lines):
                            dl = lines[j].strip()
                            if dl.startswith('|') and dl.endswith('|'):
                                row_cells = [c.strip() for c in dl[1:-1].split('|')]
                                data_rows.append(row_cells)
                                j += 1
                            else:
                                break
                        tables.append({
                            'header_row': header_cells,
                            'data_rows': data_rows,
                            'source_file': source_file,
                            'table_index': table_idx,
                        })
                        table_idx += 1
                        i = j
                        continue
            i += 1
        return tables

    # ------------------------------------------------------------------
    # Classification
    # ------------------------------------------------------------------

    def _classify(self, text: str, tables: list, log_entries: list) -> dict:
        text_lower = text.lower()

        acq_found = [s for s in ACQUISITION_SIGNALS if s in text_lower]
        inv_found = [s for s in INVESTMENT_SIGNALS if s in text_lower]

        if len(acq_found) > len(inv_found):
            hypothesis = 'acquisition'
        elif len(inv_found) > len(acq_found):
            hypothesis = 'investment'
        else:
            hypothesis = 'ambiguous'

        log_entries.append(self._log('INFO',
            f'Deal type: {hypothesis} (acq_signals={len(acq_found)}, inv_signals={len(inv_found)})'))

        companies = self._detect_companies(text)
        geo, currency = self._detect_geography(text_lower)

        return {
            'deal_type_hypothesis': hypothesis,
            'deal_type_signals': {
                'acquisition_signals_found': acq_found,
                'investment_signals_found': inv_found,
            },
            'companies_detected': companies,
            'geographic_region': geo,
            'geographic_currency': currency,
            'multi_deal_flag': False,
        }

    def _detect_companies(self, text: str) -> list:
        matches = COMPANY_PATTERN.findall(text)
        seen = {}
        for m in matches:
            clean = m.strip()
            key = clean.lower()
            if key not in seen:
                seen[key] = clean
        return list(seen.values())[:20]  # cap at 20

    def _detect_geography(self, text_lower: str):
        geo = None
        currency = None
        for region, signals in GEOGRAPHY_SIGNALS.items():
            if any(s in text_lower for s in signals):
                geo = region
                break
        for cur, signals in CURRENCY_SIGNALS.items():
            if any(s in text_lower for s in signals):
                currency = cur
                break
        return geo, currency

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _build_notes(self, source_files: list, classification: dict) -> str:
        notes = []
        for sf in source_files:
            if not sf['extraction_success']:
                notes.append(f"Extraction failed for {sf['filename']}: {sf['extraction_error']}")
        if classification['deal_type_hypothesis'] == 'ambiguous':
            notes.append('Deal type could not be determined — HITL trigger raised.')
        return ' | '.join(notes) if notes else 'All files processed successfully.'

    @staticmethod
    def _log(severity: str, action: str, detail: str = '') -> dict:
        return {
            'timestamp': datetime.datetime.utcnow().isoformat() + 'Z',
            'agent': 'agent1',
            'action': action,
            'detail': detail,
            'severity': severity,
            'human_input_required': False,
            'human_input_received': None,
        }
