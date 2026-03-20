# Deal Intake System — Implementation Task

Build a complete multi-agent deal intake, triage, and IC write-up system for a private equity firm.

## Project Structure to Create

```
deal-intake-system/
├── agents/
│   ├── agent1_ingest.py        # File ingestion & routing
│   ├── agent2a_extract.py      # Data extraction & scoring
│   ├── agent2b_scorecard.py    # Excel scorecard generation
│   ├── agent3a_acquisition.py  # IC memo (acquisition)
│   ├── agent3b_investment.py   # IC memo (investment)
│   └── orchestrator.py         # Pipeline coordinator
├── config/
│   ├── investment_criteria_schema.json   # Full criteria schema
│   ├── orchestrator_config.json          # Default config
│   ├── ic_template_acquisition.md        # Acquisition memo template
│   └── ic_template_investment.md         # Investment memo template
├── intake/                     # Raw uploads (created at runtime)
├── extracted/                  # Structured JSON per deal
├── scorecards/                 # Excel files
├── writeups/                   # IC memos
├── logs/                       # Agent execution logs
├── tmp/                        # Scratch space
├── tests/
│   ├── sample_deal_teaser.md   # Synthetic test deal
│   └── test_pipeline.py        # End-to-end test
├── run_pipeline.py             # CLI entry point
└── README.md
```

---

## AGENT SPECIFICATIONS

### Agent 1 — agents/agent1_ingest.py

**Class: `Agent1Ingestor`**

```python
class Agent1Ingestor:
    def __init__(self, base_dir: str)
    def run(self, file_paths: list[str], deal_id: str, run_id: str) -> dict
    # Returns: agent1_handoff dict
```

Logic:
1. For each file: validate existence, detect type (by extension + magic bytes), check integrity
2. Extract content by type:
   - PDF: use PyPDF2 or pdfplumber if available, fallback to plain read
   - Excel/CSV: use openpyxl / csv module
   - Email (.eml): use Python `email` stdlib
   - Markdown/TXT: plain text read + parse markdown tables
3. Classify deal type: scan text for acquisition vs investment signal words
4. Detect companies: regex for "Ltd", "Limited", "PLC", "LLP", "GmbH", etc.
5. Detect geography: scan for UK/EU signals, £/€ symbols, +44 phone prefix
6. Return handoff JSON matching the schema exactly (see schema below)

**Output schema** (`/extracted/{deal_id}/agent1_handoff.json`):
```json
{
  "deal_id": "DL-20260320-0001",
  "ingestion_id": "DL-20260320-0001",
  "timestamp": "2026-03-20T06:09:00Z",
  "source_files": [...],
  "extracted_content": {
    "raw_text": "...",
    "tables": [...],
    "email_metadata": {...},
    "attachments": [...]
  },
  "classification": {
    "deal_type_hypothesis": "acquisition|investment|ambiguous",
    "deal_type_signals": {
      "acquisition_signals_found": [...],
      "investment_signals_found": [...]
    },
    "companies_detected": [...],
    "geographic_region": "UK|EU|null",
    "geographic_currency": "GBP|EUR|null",
    "multi_deal_flag": false
  },
  "human_loop_triggers": [],
  "log_entries": [],
  "agent1_processing_notes": ""
}
```

---

### Agent 2a — agents/agent2a_extract.py

**Class: `Agent2aExtractor`**

```python
class Agent2aExtractor:
    def __init__(self, base_dir: str)
    def run(self, agent1_handoff: dict) -> dict
    # Returns: agent2_handoff dict
```

Investment criteria fields to extract and score (satisfaction: STRICT/MODERATE/FAIL/BLACK):

**Category 1: Recurring Revenue Bias**
- `recurring_revenue_pct`: STRICT >50%, MODERATE 30-50%, FAIL <30%
- `cashflow_predictability`: STRICT=contracted/predictable, MODERATE=partial, FAIL=lumpy
- `churn_rate`: STRICT <10%, MODERATE 10-20%, FAIL >20%

**Category 2: Platform Logic**
- `platform_or_bolt_on_potential`: STRICT=clear evidence, MODERATE=some potential, FAIL=no fit
- `market_fragmentation`: STRICT=highly fragmented, MODERATE=some, FAIL=consolidated
- `tech_enabled_margin_expansion`: STRICT=clear opportunity, MODERATE=some gaps, FAIL=already optimised

**Category 3: Margin Expansion Opportunity**
- `undermanaged_flag`: STRICT=clearly undermanaged, MODERATE=some inefficiencies, FAIL=well-managed
- `pricing_discipline`: STRICT=weak pricing (upside), MODERATE=some gaps, FAIL=already optimised
- `systems_maturity`: STRICT=no/limited systems, MODERATE=basic, FAIL=mature
- `founder_dependency_ops`: STRICT=founder-heavy (opportunity), MODERATE=some, FAIL=professional team

**Category 4: Financial Profile**
- `revenue_gbp`: STRICT £3m-£15m, MODERATE £1.5m-£3m or £15m-£25m, FAIL outside
- `ebitda_gbp`: STRICT £750k-£3m, MODERATE £500k-£750k or £3m-£5m, FAIL outside
- `entry_multiple`: STRICT <6x, MODERATE 6x-8x, FAIL >8x
- `dscr_post_acquisition`: STRICT >1.5x, MODERATE 1.2x-1.5x, FAIL <1.2x (calculate with standard assumptions if not stated: 50% LTV, 7.5% interest, 5yr amortisation)

**Category 5: Capital Discipline**
- `working_capital_intensity`: STRICT=low, MODERATE=medium, FAIL=high
- `customer_concentration`: STRICT no customer >15%, MODERATE 15-25%, FAIL >25%
- `industry_trajectory`: STRICT=growing/stable, MODERATE=flat, FAIL=declining

**Category 6: Red Flags**
- `single_contract_dependency`: STRICT no contract >25%, MODERATE 20-25%, FAIL >25%
- `aggressive_addbacks`: STRICT=clean, MODERATE=some adjustments, FAIL=aggressive
- `customer_disputes`: STRICT=none, MODERATE=resolved, FAIL=active
- `regulatory_exposure`: STRICT=none/minimal, MODERATE=manageable, FAIL=significant
- `founder_essential`: STRICT=not essential, MODERATE=manageable, FAIL=critical

**Constraints**
- `automation_tolerance`: PASS/FAIL/BLACK
- `geographic_fit`: PASS/FAIL/BLACK

For EACH metric:
1. Search raw_text and tables for relevant data
2. Extract the value (quote directly from source)
3. Score it against thresholds
4. Generate evidence citation
5. Flag as boundary=True if score is on MODERATE/FAIL border
6. Never infer — BLACK if not in source material

Compute overall_assessment:
- strict_count, moderate_count, fail_count, black_count
- preliminary_verdict: PROCEED / PROCEED WITH CAUTION / LIKELY FAIL / INSUFFICIENT DATA
- critical_fails: list of critical fields that scored FAIL

**Output**: `/extracted/{deal_id}/agent2_handoff.json`

---

### Agent 2b — agents/agent2b_scorecard.py

**Class: `Agent2bScorecard`**

```python
class Agent2bScorecard:
    def __init__(self, base_dir: str)
    def run(self, agent2_handoff: dict) -> str
    # Returns: path to generated .xlsx file
```

Generate Excel workbook with 4 sheets using openpyxl:

**Sheet 1: "Deal Scorecard"**
- Row 1: Category headers (merged cells, dark navy #003366 bg, white text)
- Row 2: Metric headers (bold)
- Row 3+: One row per company
- Cell colours: GREEN #C6EFCE (STRICT/PASS), YELLOW #FFEB9C (MODERATE), RED #FFC7CE (FAIL), BLACK #000000 with white text (BLACK/missing)
- Cell content: extracted_value (NOT the satisfaction level)
- Cell comments: qualitative notes if present
- Freeze panes at C3
- Auto-fit column widths (min 15 chars)
- Landscape print, repeat header rows

Column order (exact):
1. Company Name
2. Deal Type
3. [Recurring Revenue Bias] Recurring Revenue %, Cashflow Predictability, Churn Rate
4. [Platform Logic] Platform/Bolt-on Potential, Market Fragmentation, Tech-Enabled Margin Expansion
5. [Margin Expansion] Undermanaged Flag, Pricing Discipline, Systems Maturity, Founder Dependency (Ops)
6. [Financial Profile] Revenue (£), EBITDA (£), Entry Multiple, DSCR Post-Acquisition
7. [Capital Discipline] Working Capital Intensity, Customer Concentration, Industry Trajectory
8. [Red Flags] Single Contract Dependency, Aggressive Addbacks, Customer Disputes, Regulatory Exposure, Founder Essential
9. [Constraints] Automation Tolerance, Geographic Fit
10. Overall Verdict, Supplementary Notes

**Sheet 2: "Legend"** — colour key + category descriptions + thresholds + generation metadata

**Sheet 3: "Research Gaps"** — table from research_gaps array with priority colour coding

**Sheet 4: "Detailed Notes"** — supplementary notes, HITL resolutions, log summary

Save to: `/scorecards/{deal_id}/{company_name}_scorecard_{YYYY-MM-DD}.xlsx`

---

### Agent 3a — agents/agent3a_acquisition.py

**Class: `Agent3aAcquisition`**

```python
class Agent3aAcquisition:
    def __init__(self, base_dir: str)
    def run(self, agent2_handoff: dict, scorecard_path: str = None) -> str
    # Returns: path to generated .md file
```

Generate acquisition IC memo as Markdown. Sections (all required):

1. Cover Page (deal ref, classification, parties, date)
2. Executive Summary (prose only, max 400 words, includes recommendation)
3. Transaction Overview (structure, price table, financing table, timeline table, CPs)
4. Acquirer Overview (firm profile, thesis, strategic fit)
5. Target Company Overview (business description, financials table, recurring revenue profile, management, ownership)
6. Market & Industry Context (TAM, competitive landscape, regulatory)
7. Strategic Rationale (primary drivers, strategic fit, counterfactual, build vs buy)
8. Synergies & Value Creation (revenue/cost/ops synergy tables, one-time costs, NPV)
9. Valuation & Financial Analysis (entry valuation table, returns, sensitivity table, comps)
10. Financing Structure (sources & uses table, DSCR analysis, balance sheet impact)
11. Due Diligence Summary (workstreams table, initial findings, outstanding items from research_gaps)
12. Risk Factors & Mitigants (table: Risk | Rating H/M/L | Mitigant — map from scorecard scores)
13. Integration Plan (governance, phases table, workstreams, talent retention)
14. Stakeholder Considerations (table)
15. Alternatives Considered (organic, partnership, other targets)
16. Recommendation & Next Steps (unambiguous recommendation + conditions + next steps table)
17. Appendix: Research Gaps (critical gaps table, assumptions register, BLACK metrics table)

**Recommendation logic** (from overall_assessment):
- PROCEED: no critical fails, strict_count >= 60% of scored
- PROCEED WITH CONDITIONS: fail_count <= 2, no critical fails
- DO NOT PROCEED: critical_fails > 0 or fail_count >= 5
- INSUFFICIENT DATA: black_count > 8

**Rules**:
- Every (Assumption) must be labelled inline
- Every (Data Gap: description) must be labelled inline
- Flag every BLACK metric in tables
- Recommendation in Executive Summary must match Section 16
- Use standard assumptions for DSCR if not extracted (50% LTV, 7.5%, 5yr)

Save to: `/writeups/{deal_id}/{company_name}_acquisition_memo_{YYYY-MM-DD}.md`

---

### Agent 3b — agents/agent3b_investment.py

**Class: `Agent3bInvestment`**

```python
class Agent3bInvestment:
    def __init__(self, base_dir: str)
    def run(self, agent2_handoff: dict, scorecard_path: str = None) -> str
    # Returns: path to generated .md file
```

Generate investment IC memo as Markdown (institutional style). Sections:

1. Header (company, date, classification, round/type)
2. The Opportunity (2-4 sentences: what, why now, headline ask)
3. Company Overview (business model, customers, geography, management)
4. Market Context (TAM, growth drivers, competitive landscape, regulatory)
5. Investment Thesis (3-5 falsifiable thesis points, each with evidence + assumption + risk; FAIL metrics = counter-thesis points)
6. Financial Snapshot (consolidated table: all metrics with satisfaction ratings)
7. Operational Assessment (maturity table, improvement levers, tech opportunity, margin expansion estimate)
8. Key Risks & Mitigants (table: Risk | Severity H/M/L | Mitigant — from scorecard)
9. Deal Structure & Terms (structure, valuation table, key terms table, capital required)
10. Value Creation Plan (100-day plan table, 12-month targets table, systems roadmap, management assessment, exit considerations)
11. Recommendation (INVEST / INVEST WITH CONDITIONS / PASS / REQUIRES FURTHER DILIGENCE + 3-5 sentence rationale + conditions list if applicable)
12. Information Gaps & Next Steps (critical gaps table, assumptions register, BLACK metrics, DD workstreams, next steps table, management questions list)

**Recommendation logic**:
- INVEST: no fails, strict_count >= 55% of scored
- INVEST WITH CONDITIONS: fail_count <= 2, no critical fails
- PASS: critical_fails > 0 or fail_count >= 5
- REQUIRES FURTHER DILIGENCE: black_count > 40% of total metrics

Save to: `/writeups/{deal_id}/{company_name}_investment_memo_{YYYY-MM-DD}.md`

---

### Orchestrator — agents/orchestrator.py

**Class: `Orchestrator`**

```python
class Orchestrator:
    def __init__(self, base_dir: str, config: dict = None)
    def run_pipeline(self, file_paths: list[str]) -> dict
    # Returns: final pipeline state dict
```

Pipeline steps (in strict order):
1. INTAKE: assign deal_id (DL-YYYYMMDD-NNNN), create directories, init state
2. AGENT1: invoke Agent1Ingestor, save handoff, collect HITL triggers
3. HITL_RESOLUTION: classify triggers (BLOCKING/IMPORTANT/INFORMATIONAL), present to user if BLOCKING
4. AGENT2A: invoke Agent2aExtractor, save handoff, collect HITL triggers
5. AGENT2B: invoke Agent2bScorecard, save scorecard path
6. ROUTING: determine deal_type from agent2_handoff, route to 3a or 3b
7. AGENT3: invoke Agent3a or Agent3b, save writeup path
8. QC: run 10 quality checks (file exists, opens, metrics coverage, recommendation alignment, HITL resolved, gaps present, assumptions flagged)
9. DELIVERY: compile research gap report + compose completion notification

**Pipeline state** (written to `/tmp/{deal_id}/pipeline_state.json` after each step):
```json
{
  "deal_id": "...",
  "run_id": "...",
  "pipeline_start": "...",
  "pipeline_end": null,
  "status": "running|paused_for_hitl|completed|failed|partial",
  "current_step": "INTAKE|AGENT1|...",
  "completed_steps": [],
  "outputs": {
    "agent1_handoff_path": null,
    "agent2_handoff_path": null,
    "scorecard_path": null,
    "writeup_path": null,
    "master_log_path": null
  },
  "hitl_queue": [],
  "hitl_resolved": [],
  "agent_errors": []
}
```

**Master log** format (merged from all agents):
```json
{
  "deal_id": "...",
  "run_id": "...",
  "log": [
    {
      "timestamp": "...",
      "agent": "orchestrator|agent1|agent2a|agent2b|agent3a|agent3b",
      "action": "...",
      "detail": "...",
      "severity": "INFO|WARNING|CRITICAL",
      "human_input_required": false,
      "human_input_received": null
    }
  ],
  "final_outputs": {...},
  "quality_checks": [...]
}
```

Save master log to: `/logs/deal_{deal_id}_pipeline_log_{YYYY-MM-DD}.json`

**HITL handling**: For this MVP, print HITL questions to stdout and read response from stdin. Format:
```
⏸  PIPELINE PAUSED — YOUR INPUT REQUIRED
[HITL-001] AMBIGUOUS_DEAL_TYPE
Source: agent1
Cannot determine deal type. Which IC template?
  (A) Acquisition memo
  (B) Investment memo
→ Enter selection:
```

**Completion notification**: Print formatted summary to stdout with:
- Deal name, type, recommendation
- Scorecard summary: X STRICT, Y MODERATE, Z FAIL, W MISSING
- Confidence level (HIGH ≥70% data / MEDIUM 50-70% / LOW <50%)
- File paths for all outputs
- Any unresolved HITL items
- Top 3 research gaps

---

### CLI Entry Point — run_pipeline.py

```python
#!/usr/bin/env python3
"""
Deal Intake Pipeline — CLI

Usage:
  python run_pipeline.py <file1> [file2] [file3] ...
  python run_pipeline.py --resume <deal_id>
  python run_pipeline.py --test  # runs with sample_deal_teaser.md
"""
```

Usage examples:
```bash
python run_pipeline.py deal_materials/acme_teaser.pdf
python run_pipeline.py teaser.pdf financials.xlsx email.eml
python run_pipeline.py --test
python run_pipeline.py --resume DL-20260320-0001
```

---

### Test File — tests/sample_deal_teaser.md

Create a realistic synthetic deal teaser for a UK business that exercises the full system:

```markdown
# Confidential Information Memorandum
## Project Ironbridge — A Leading UK Facilities Management Business

**STRICTLY CONFIDENTIAL**

Hawksmoor Corporate Finance is pleased to present Project Ironbridge, an exclusive
sale process for a profitable UK facilities management and compliance services business.

### Business Overview
Ironbridge FM Services Limited ("Ironbridge" or the "Company") is a Birmingham-based
provider of planned and reactive facilities management, fire safety compliance, and
building services to commercial property owners and housing associations across the
Midlands and North of England.

Founded in 2009 by Managing Director James Whitfield, the Company has grown organically
to become a regional market leader with a strong contracted revenue base.

### Financial Highlights
- Revenue: £7.2m (FY2025, year ended 31 March 2025)
- EBITDA: £1.45m (adjusted, pre-addbacks of £180k)
- EBITDA Margin: 20.1%
- Revenue growth: 12% year-on-year (FY2024: £6.4m)
- Recurring/contracted revenue: 68% of total revenue
- Average contract duration: 3 years
- Churn rate: 7% annually

### Deal Overview
The vendor is seeking a full exit at an asking price of £7.8m (EV), implying a multiple
of 5.4x adjusted EBITDA. The founder James Whitfield is open to a 12-month transition
period with an appropriate earn-out structure.

### Customer Profile
- 142 active clients
- Largest client: 18% of revenue (Birmingham City Council — 5-year framework agreement)
- Top 3 clients: 41% of revenue
- No client disputes or legal proceedings
- 5-year Birmingham City Council framework expires March 2027 — renewal in progress

### Operations
- 47 full-time staff; 12 subcontractors
- Offices: Birmingham (HQ) and Leeds
- Software: Simpro (job management), Sage 200 (accounts), no CRM in use
- Pricing: ad hoc, set by James Whitfield — no formal rate card
- All key client relationships managed by James Whitfield personally

### Market Context
The UK facilities management market is estimated at £120bn and highly fragmented,
with thousands of regional operators and no single player commanding >5% market share.
ESG-driven compliance requirements (fire safety, EPC ratings) are creating structural
demand tailwinds.

### Regulatory
The Company holds BAFE, Gas Safe, and NICEIC registrations. No regulatory issues.
```

Make it detailed enough to exercise most of the scoring criteria.

---

### Config — config/investment_criteria_schema.json

Create the full flat schema with all fields, thresholds, and missing conditions as specified in the system architecture.

### Config — config/orchestrator_config.json

```json
{
  "hitl_delivery": "inline",
  "hitl_timeout_hours": {
    "BLOCKING": null,
    "IMPORTANT": 48,
    "INFORMATIONAL": 0
  },
  "on_likely_fail": "complete_pipeline",
  "batch_mode": "sequential",
  "max_parallel_deals": 1,
  "auto_proceed_on_informational": true,
  "auto_proceed_on_important_after_timeout": true,
  "important_timeout_action": "proceed_with_assumption",
  "log_verbosity": "full",
  "output_formats": ["md"],
  "notify_on_completion": true,
  "quality_check_strict": true
}
```

---

## README.md

Write a clear README covering:
- What this system does
- Requirements (Python 3.9+, openpyxl, python-docx)
- Installation
- Usage (`python run_pipeline.py <files>`)
- Directory structure
- Agent descriptions
- Output files
- How HITL works
- How to run the test

---

## IMPLEMENTATION NOTES

1. **Use only stdlib + openpyxl + python-docx** — no OpenAI/Anthropic API calls. Agents are pure Python logic that process text using pattern matching, regex, and keyword search.

2. **PDF parsing**: Try `import pdfplumber` first; if not available try `import PyPDF2`; if neither, use a simple byte-level text extractor or note "PDF parsing library not available" in the log and extract what text is readable.

3. **All agents are Python classes** that take structured input and return structured output. The orchestrator wires them together.

4. **HITL in MVP**: stdin/stdout. Print the question, read the answer with `input()`. Record the response in the state.

5. **Scoring is keyword/pattern based**:
   - Financial figures: regex for `£X.Xm`, `£Xk`, `revenue: £X`, etc.
   - Percentages: regex for `X%` near relevant keywords
   - Qualitative: keyword matching against signal word lists
   - Everything else: BLACK (not stated)

6. **Every agent writes its log entries** as a list in the returned dict. The orchestrator merges them.

7. **The system must actually run end-to-end** with the sample teaser and produce:
   - `/extracted/DL-*/agent1_handoff.json` ✓
   - `/extracted/DL-*/agent2_handoff.json` ✓
   - `/scorecards/DL-*/*_scorecard_*.xlsx` ✓
   - `/writeups/DL-*/*_acquisition_memo_*.md` ✓
   - `/logs/deal_DL-*_pipeline_log_*.json` ✓

8. **Test**: `python run_pipeline.py --test` should run the full pipeline on the sample teaser without errors and print the completion notification.

When completely finished, run:
openclaw system event --text "Done: Deal intake system implemented — all 6 agents + orchestrator + CLI + tests complete. Run: cd ~/Projects/deal-intake-system && python run_pipeline.py --test" --mode now
