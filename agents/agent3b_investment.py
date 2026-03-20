"""
Agent 3b — IC Write-Up: Investment Deals
Generates a first-pass investment IC memo (institutional style) from Agent 2a output.
"""
import json
import re
import datetime
import os
from pathlib import Path


class Agent3bInvestment:
    CRITICAL_FIELDS = [
        "revenue_gbp", "ebitda_gbp", "entry_multiple", "dscr_post_acquisition",
        "customer_concentration", "single_contract_dependency",
        "founder_essential", "geographic_fit"
    ]

    SAT_EMOJI = {
        "STRICT": "✅", "MODERATE": "🟡", "FAIL": "🔴", "BLACK": "⬛",
        "PASS": "✅", "N/A": "—"
    }

    def __init__(self, base_dir: str):
        self.base_dir = Path(base_dir)
        self.log_entries = []

    def run(self, agent2_handoff: dict, scorecard_path: str = None) -> str:
        self._log("WRITEUP_STARTED", "Beginning investment IC memo generation")

        if agent2_handoff.get("deal_type") == "acquisition":
            raise ValueError("Incorrect routing: deal_type is 'acquisition'. Route to Agent 3a.")

        company = agent2_handoff.get("company_name", "Unknown Company")
        deal_id = agent2_handoff.get("deal_id", "UNKNOWN")
        metrics = agent2_handoff.get("metrics", {})
        constraints = agent2_handoff.get("constraints", {})
        assessment = agent2_handoff.get("overall_assessment", {})
        gaps = agent2_handoff.get("research_gaps", [])
        notes = agent2_handoff.get("supplementary_notes", {})
        fin_quality = agent2_handoff.get("financial_data_quality", {})

        recommendation = self._derive_recommendation(assessment)

        sections = [
            self._header(company, deal_id, agent2_handoff),
            self._opportunity(company, metrics, constraints, notes),
            self._company_overview(company, metrics, constraints, notes),
            self._market_context(metrics, notes),
            self._investment_thesis(metrics, assessment),
            self._financial_snapshot(metrics, fin_quality),
            self._operational_assessment(metrics),
            self._key_risks(metrics, constraints),
            self._deal_structure(metrics, notes),
            self._value_creation(metrics, notes),
            self._recommendation_section(recommendation, assessment, metrics, gaps),
            self._info_gaps(gaps, metrics, constraints),
        ]

        memo = "\n\n---\n\n".join(sections)

        out_dir = self.base_dir / "writeups" / deal_id
        out_dir.mkdir(parents=True, exist_ok=True)
        date_str = datetime.date.today().strftime("%Y-%m-%d")
        safe_name = re.sub(r'[^a-zA-Z0-9_\-]', '_', company)
        out_path = out_dir / f"{safe_name}_investment_memo_{date_str}.md"

        if out_path.exists():
            counter = 2
            while (out_dir / f"{safe_name}_investment_memo_{date_str}_{counter}.md").exists():
                counter += 1
            out_path = out_dir / f"{safe_name}_investment_memo_{date_str}_{counter}.md"

        out_path.write_text(memo, encoding="utf-8")
        self._log("WRITEUP_COMPLETED", f"Saved to {out_path}")
        return str(out_path)

    # ------------------------------------------------------------------
    def _derive_recommendation(self, assessment: dict) -> str:
        critical_fails = assessment.get("critical_fails", [])
        fail_count = assessment.get("fail_count", 0)
        strict_count = assessment.get("strict_count", 0)
        black_count = assessment.get("black_count", 0)
        total_scored = assessment.get("total_scored", 1) or 1
        total_metrics = strict_count + assessment.get("moderate_count", 0) + fail_count + black_count or 1

        if critical_fails or fail_count >= 5:
            return "PASS"
        if black_count > total_metrics * 0.40:
            return "REQUIRES FURTHER DILIGENCE"
        if fail_count == 0 and strict_count >= total_scored * 0.55:
            return "INVEST"
        if fail_count <= 2:
            return "INVEST WITH CONDITIONS"
        return "INVEST WITH CONDITIONS"

    def _mv(self, metrics, field, key="extracted_value", default="(Data Gap: not provided)"):
        return metrics.get(field, {}).get(key, default) or default

    def _sat(self, metrics, field):
        return metrics.get(field, {}).get("satisfaction", "BLACK")

    def _csat(self, constraints, field):
        return constraints.get(field, {}).get("status", "BLACK")

    def _evidence(self, metrics, field):
        return metrics.get(field, {}).get("evidence", "No evidence available")

    def _badge(self, sat):
        return self.SAT_EMOJI.get(sat, "—")

    def _log(self, action, detail, severity="INFO"):
        self.log_entries.append({
            "timestamp": datetime.datetime.utcnow().isoformat() + "Z",
            "action": action, "detail": detail, "severity": severity
        })

    # ------------------------------------------------------------------
    def _header(self, company, deal_id, handoff):
        date_str = datetime.date.today().strftime("%d %B %Y")
        geo = handoff.get("company_profile", {}).get("geography") or "(Data Gap)"
        sector = handoff.get("company_profile", {}).get("sector") or "(Data Gap)"
        return f"""# INVESTMENT MEMORANDUM
## {company}

```
Date:             {date_str}
Classification:   CONFIDENTIAL — NOT FOR DISTRIBUTION
Deal Reference:   {deal_id}

Company:          {company}
Geography:        {geo}
Sector:           {sector}
Stage:            Established SME (Assumption)
Round / Type:     Growth capital / minority stake (Assumption — confirm with vendor)

Prepared by:      Agent 3b — Automated First-Pass IC Memo System v0.1-MVP
Analyst Review:   REQUIRED BEFORE IC PRESENTATION
Status:           DRAFT
```"""

    def _opportunity(self, company, metrics, constraints, notes):
        revenue = self._mv(metrics, "revenue_gbp")
        entry = self._mv(metrics, "entry_multiple")
        geo_status = self._csat(constraints, "geographic_fit")

        context = ""
        if isinstance(notes, dict):
            context = notes.get("strategic_context") or notes.get("reason_for_sale") or ""

        return f"""## The Opportunity

{company} is a UK-based operating business generating {revenue} in revenue, presenting as a potential investment opportunity for the Firm. {context or "(Data Gap: strategic context not stated in source materials.)"} The Firm is reviewing this opportunity given its alignment with the recurring revenue and operational improvement mandate. The implied entry multiple is {entry} EV/EBITDA (Assumption: based on available data). Geographic fit: {self._badge(geo_status)} {geo_status}. (Data Gap: investment amount and stake % not confirmed from source materials.)"""

    def _company_overview(self, company, metrics, constraints, notes):
        rec_rev = self._mv(metrics, "recurring_revenue_pct")
        churn = self._mv(metrics, "churn_rate")
        founder = self._mv(metrics, "founder_dependency_ops")
        geo_status = self._csat(constraints, "geographic_fit")

        biz_desc = mgmt = customers = ""
        if isinstance(notes, dict):
            biz_desc = notes.get("strategic_context") or notes.get("other") or ""
            mgmt = notes.get("management_team") or ""
            customers = notes.get("key_customers") or ""

        return f"""## Company Overview

### 3.1 Business Model & Revenue Streams

{biz_desc or f"(Data Gap: detailed business description not available — recommend management presentation for {company}.)"}

Recurring revenue: **{rec_rev}** ({self._badge(self._sat(metrics, "recurring_revenue_pct"))} {self._sat(metrics, "recurring_revenue_pct")} — threshold >50%)
Churn rate: **{churn}** ({self._badge(self._sat(metrics, "churn_rate"))} {self._sat(metrics, "churn_rate")} — threshold <10%)

### 3.2 Customer Segments & Go-to-Market

{customers or "(Data Gap: customer segment detail not available from source materials.)"}

Customer concentration: **{self._mv(metrics, "customer_concentration")}** ({self._badge(self._sat(metrics, "customer_concentration"))} {self._sat(metrics, "customer_concentration")})

### 3.3 Geographic Footprint

Geographic fit: {self._badge(geo_status)} **{geo_status}** — UK primary mandate.
{"**Note: Geographic fit scored FAIL.** This is a mandate-level issue requiring IC discussion before proceeding." if geo_status == "FAIL" else "Business operates within the Firm's geographic mandate."}

### 3.4 Management Team

{mgmt or "(Data Gap: management team profiles not available — management presentation recommended as next step.)"}

Founder dependency (ops): **{founder}** ({self._badge(self._sat(metrics, "founder_dependency_ops"))} {self._sat(metrics, "founder_dependency_ops")})
Founder essential: **{self._mv(metrics, "founder_essential")}** ({self._badge(self._sat(metrics, "founder_essential"))} {self._sat(metrics, "founder_essential")})"""

    def _market_context(self, metrics, notes):
        industry = self._mv(metrics, "industry_trajectory")
        fragmentation = self._mv(metrics, "market_fragmentation")
        reg = self._mv(metrics, "regulatory_exposure")

        return f"""## Market Context

### 4.1 Industry & TAM

Industry trajectory: **{industry}** ({self._badge(self._sat(metrics, "industry_trajectory"))} {self._sat(metrics, "industry_trajectory")})
{self._evidence(metrics, "industry_trajectory")}

(Data Gap: independent TAM research not completed. Commission market sizing report prior to IC.)

### 4.2 Secular Growth Drivers

(Assumption: structural tailwinds identified from source materials where available; otherwise based on sector knowledge.)
- Digitalisation and process automation demand across SME sectors
- ESG and compliance requirements driving outsourced specialist services
- Fragmented markets creating consolidation opportunities for platforms

### 4.3 Competitive Landscape

Market fragmentation: **{fragmentation}** ({self._badge(self._sat(metrics, "market_fragmentation"))} {self._sat(metrics, "market_fragmentation")})
{self._evidence(metrics, "market_fragmentation")}

(Data Gap: detailed competitor mapping not completed.)

### 4.4 Regulatory Environment

Regulatory exposure: **{reg}** ({self._badge(self._sat(metrics, "regulatory_exposure"))} {self._sat(metrics, "regulatory_exposure")})
{self._evidence(metrics, "regulatory_exposure")}"""

    def _investment_thesis(self, metrics, assessment):
        points = []
        counter_points = []

        # Build thesis points from STRICT metrics
        for field, data in metrics.items():
            sat = data.get("satisfaction", "BLACK")
            evidence = data.get("evidence", "")
            label = field.replace("_", " ").title()
            if sat == "STRICT":
                points.append(
                    f"**THESIS: {label} is a core strength.**\n\n"
                    f"Evidence: {evidence}\n"
                    f"Assumption: This metric remains stable post-investment and is not dependent on single events.\n"
                    f"Risk: See Key Risks section."
                )
            elif sat == "FAIL":
                counter_points.append(
                    f"**COUNTER-THESIS: {label} is a material risk.**\n\n"
                    f"Evidence: {evidence}\n"
                    f"This must be addressed in the value creation plan and deal structure. See Key Risks."
                )

        # Cap at 5 thesis points, 3 counter-thesis
        selected = points[:5]
        if not selected:
            selected = ["(Data Gap: Insufficient STRICT-rated metrics to build a strong thesis. "
                        "Additional management data required before thesis can be validated.)"]

        thesis_text = "\n\n".join(f"**Thesis Point {i+1}:** {p}" for i, p in enumerate(selected))
        counter_text = "\n\n".join(counter_points[:3]) if counter_points else ""

        return f"""## Investment Thesis

{thesis_text}

{"### Counter-Thesis Points\n\n" + counter_text if counter_text else ""}"""

    def _financial_snapshot(self, metrics, fin_quality):
        accounts_type = fin_quality.get("accounts_type", "unknown")
        period = fin_quality.get("financial_period", "not stated")
        currency = fin_quality.get("currency", "GBP")
        addbacks = fin_quality.get("addbacks_present", False)

        rows = [
            ("Revenue", "revenue_gbp"),
            ("EBITDA", "ebitda_gbp"),
            ("EBITDA Margin %", None),
            ("Recurring Revenue %", "recurring_revenue_pct"),
            ("Churn Rate", "churn_rate"),
            ("Entry Multiple", "entry_multiple"),
            ("DSCR (post-acq)", "dscr_post_acquisition"),
        ]

        table_rows = ""
        for label, field in rows:
            if field:
                val = self._mv(metrics, field)
                sat = self._sat(metrics, field)
                table_rows += f"| {label} | {val} | {period} | Extracted | {self._badge(sat)} {sat} |\n"
            else:
                table_rows += f"| {label} | (Data Gap: derive from revenue/EBITDA) | {period} | Derived | — |\n"

        addbacks_note = ""
        if addbacks:
            addbacks_note = f"\n> **Addbacks note:** Vendor has presented adjusted EBITDA incorporating addbacks. Independent QoE review recommended."

        return f"""## Financial Snapshot

```
Accounts type:    {accounts_type}
Financial period: {period}
Currency:         {currency}
Addbacks:         {"Present — see note below" if addbacks else "Not stated"}
```

| Metric | Value | Period | Source | Assessment |
|--------|-------|--------|--------|------------|
{table_rows}
{addbacks_note}"""

    def _operational_assessment(self, metrics):
        dims = [
            ("Management reporting & MI", "has_management_reporting" if "has_management_reporting" in metrics else "systems_maturity"),
            ("Pricing discipline", "pricing_discipline"),
            ("Systems & technology", "systems_maturity"),
            ("Organisational structure", "founder_dependency_ops"),
        ]

        table_rows = ""
        for label, field in dims:
            val = self._mv(metrics, field)
            sat = self._sat(metrics, field)
            ev = self._evidence(metrics, field)
            table_rows += f"| {label} | {val} | {ev[:60] if ev else '—'} | {self._badge(sat)} {sat} |\n"

        tech = self._mv(metrics, "tech_enabled_margin_expansion")
        tech_sat = self._sat(metrics, "tech_enabled_margin_expansion")
        auto_sat = self._csat({"automation_tolerance": metrics.get("automation_tolerance", {})}, "automation_tolerance") if "automation_tolerance" in metrics else "BLACK"

        return f"""## Operational Assessment

### 7.1 Current Operational Maturity

| Dimension | Assessment | Evidence | Score |
|-----------|------------|----------|-------|
{table_rows}

### 7.2 Identified Improvement Levers

{"The business exhibits material operational improvement potential consistent with the Firm's thesis." if any(metrics.get(f, {}).get("satisfaction") == "STRICT" for f in ["undermanaged_flag", "pricing_discipline", "systems_maturity"]) else "(Data Gap: Insufficient operational detail to identify specific improvement levers. Operational DD required.)"}

### 7.3 Technology & Automation Opportunity

Tech-enabled margin expansion: **{tech}** ({self._badge(tech_sat)} {tech_sat})
Automation tolerance: ({self._badge(auto_sat)} {auto_sat})

{"The business exhibits material technology-enabled margin expansion potential. Conservative estimate: 3–5pp EBITDA margin improvement over 24 months. (Assumption: pending operational DD)" if tech_sat in ("STRICT", "MODERATE") else "(Data Gap: Insufficient operational context to assess technology opportunity.)"}"""

    def _key_risks(self, metrics, constraints):
        rows = []
        for field, data in {**metrics, **constraints}.items():
            sat = data.get("satisfaction") or data.get("status", "BLACK")
            if sat == "FAIL":
                rating = "H"
            elif sat == "MODERATE" and data.get("boundary"):
                rating = "H"
            elif sat in ("MODERATE", "BLACK"):
                rating = "M"
            else:
                rating = "L"
            ev = data.get("evidence", "—")
            rows.append(f"| {field.replace('_',' ').title()} | {rating} | {ev[:60] if ev else '—'} | Review during DD |")

        rows.append("| Key man / founder dependency | M | See founder_essential score | Earn-out; management hire |")
        rows.append("| Market / macro | M | External conditions | Diversified customer base |")

        table = "\n".join(rows[:15])
        return f"""## Key Risks & Mitigants

> FAIL = HIGH risk. MODERATE boundary = HIGH. MODERATE = MEDIUM. BLACK = MEDIUM (unknown). STRICT = LOW.

| Risk Factor | Severity (H/M/L) | Evidence / Basis | Mitigant / Open Question |
|-------------|-----------------|------------------|--------------------------|
{table}

**Unassessed risks (BLACK metrics):** {", ".join(f for f, d in metrics.items() if d.get("satisfaction") == "BLACK") or "None"}. Treat as MEDIUM until resolved."""

    def _deal_structure(self, metrics, notes):
        entry = self._mv(metrics, "entry_multiple")
        entry_sat = self._sat(metrics, "entry_multiple")
        revenue = self._mv(metrics, "revenue_gbp")
        ebitda = self._mv(metrics, "ebitda_gbp")

        deal_prefs = ""
        if isinstance(notes, dict):
            deal_prefs = notes.get("deal_structure_preferences") or ""

        return f"""## Deal Structure & Terms

### 9.1 Proposed Structure

```
Investment type:    Growth capital / minority or majority equity (Assumption — confirm with vendor)
Stake:              TBD (Data Gap: not stated in source materials)
Entry multiple:     {entry} EV/EBITDA ({self._badge(entry_sat)} {entry_sat} — threshold <6x)
Investment amount:  (Data Gap: not stated)
```

{deal_prefs or ""}

### 9.2 Valuation & Implied Multiples

| Metric | Value | Assessment |
|--------|-------|------------|
| Enterprise Value | (Data Gap: derive from multiple × EBITDA) | — |
| EV / EBITDA | {entry} | {self._badge(entry_sat)} {entry_sat} |
| Revenue | {revenue} | {self._badge(self._sat(metrics, "revenue_gbp"))} {self._sat(metrics, "revenue_gbp")} |
| EBITDA | {ebitda} | {self._badge(self._sat(metrics, "ebitda_gbp"))} {self._sat(metrics, "ebitda_gbp")} |

(Assumption: Valuation methodology not confirmed. Independent benchmarking recommended.)

### 9.3 Key Terms & Conditions

| Term | Detail |
|------|--------|
| Board representation | (Data Gap: not stated) |
| Information rights | (Data Gap: not stated) |
| Pro-rata rights | (Data Gap: not stated) |
| Anti-dilution | (Data Gap: not stated) |
| Earn-out / deferred | (Data Gap: not stated) |

### 9.4 Capital Required

(Data Gap: Sources and uses breakdown not available. Pro forma cap table to be prepared prior to IC.)"""

    def _value_creation(self, metrics, notes):
        pricing_sat = self._sat(metrics, "pricing_discipline")
        systems_sat = self._sat(metrics, "systems_maturity")
        founder_sat = self._sat(metrics, "founder_essential")

        return f"""## Value Creation Plan

> Indicative only — to be refined following operational DD and management engagement.

### 10.1 100-Day Plan

| Priority | Action | Owner | Success Metric |
|----------|--------|-------|----------------|
| 1 | Establish management reporting / MIS | Firm + CEO | Weekly P&L live by Day 30 |
| 2 | {"Pricing review and rate card" if pricing_sat == "STRICT" else "Pricing assessment"} | Firm + CFO | {"Rate card drafted by Day 60" if pricing_sat == "STRICT" else "Pricing baseline documented"} |
| 3 | Top customer relationship review | Deal lead | Top 5 accounts visited by Day 45 |
| 4 | Systems audit and IT roadmap | IT DD | Recommendations by Day 90 |
| 5 | Org design and management assessment | CEO + Firm | Target org chart agreed by Day 90 |

### 10.2 12-Month Operational Targets

| Metric | Current | 12-Month Target | Basis |
|--------|---------|-----------------|-------|
| EBITDA Margin % | (from scorecard) | +3–5pp | (Assumption: pricing + systems) |
| Recurring Revenue % | {self._mv(metrics, "recurring_revenue_pct")} | Maintain/improve | Contract renewal programme |
| Churn Rate | {self._mv(metrics, "churn_rate")} | Reduce | Customer success programme |

### 10.3 Technology & Systems Roadmap

| Phase | Timeline | Workstream | Cost Est. |
|-------|----------|-----------|-----------|
| Phase 1 | Days 1–90 | MIS / reporting | £20–50k (Assumption) |
| Phase 2 | Months 3–9 | CRM implementation | £30–80k (Assumption) |
| Phase 3 | Months 9–18 | {"ERP / ops platform" if systems_sat == "STRICT" else "Systems review & enhancement"} | £50–150k (Assumption) |

### 10.4 Exit Considerations

| Item | Detail |
|------|--------|
| Target hold period | 3–5 years (Assumption) |
| Exit routes | Trade sale; secondary PE; MBO (Assumption) |
| Potential buyers | (Data Gap: strategic buyer analysis not completed) |
| Target exit multiple | Same as entry or modest expansion (Assumption) |
| Target MOIC | 2.0x–3.5x (Assumption: illustrative — pending LBO model) |"""

    def _recommendation_section(self, recommendation, assessment, metrics, gaps):
        rationale = assessment.get("verdict_rationale", "Based on available data.")
        fail_metrics = [f for f, d in metrics.items() if d.get("satisfaction") == "FAIL"]
        high_gaps = [g for g in gaps if g.get("priority") == "HIGH"]

        conditions = ""
        if "CONDITIONS" in recommendation:
            clist = "\n".join(
                f"{i+1}. Resolve FAIL on **{f}**: {metrics.get(f,{}).get('evidence','see scorecard')}"
                for i, f in enumerate(fail_metrics[:5])
            )
            conditions = f"\n\n**Conditions:**\n{clist or 'Review all MODERATE/FAIL metrics before proceeding.'}"

        return f"""## Recommendation

**RECOMMENDATION: {recommendation}**

{rationale}{conditions}

{"**Conditions must be satisfied before binding commitment.**" if "CONDITIONS" in recommendation else ""}"""

    def _info_gaps(self, gaps, metrics, constraints):
        critical = [g for g in gaps if g.get("blocks_ic_writeup") or g.get("priority") == "HIGH"]
        medium = [g for g in gaps if g.get("priority") == "MEDIUM"]
        black = [(f, d) for f, d in metrics.items() if d.get("satisfaction") == "BLACK"]
        high_gaps = [g for g in gaps if g.get("priority") == "HIGH"]

        critical_rows = "\n".join(
            f"| {'⚠️ ' if g.get('blocks_ic_writeup') else ''}{g.get('field','')} | {g.get('gap_description','')} | {'YES' if g.get('blocks_ic_writeup') else 'No'} | {g.get('suggested_action','')} |"
            for g in critical
        ) or "| — | No critical gaps identified | — | — |"

        medium_rows = "\n".join(
            f"| {g.get('field','')} | {g.get('gap_description','')} | {g.get('suggested_action','')} |"
            for g in medium
        ) or "| — | No medium gaps | — |"

        black_rows = "\n".join(
            f"| {f} | {d.get('notes','—')[:60]} |"
            for f, d in black
        ) or "| — | No BLACK metrics |"

        next_steps = "\n".join(
            f"| {g.get('field','')} | Deal lead | +10 days | {g.get('suggested_action','')} |"
            for g in high_gaps[:5]
        ) or "| Management meeting | Deal lead | +5 days | |"

        mgmt_qs = "\n".join(
            f"{i+1}. {g.get('suggested_action','').replace('Request ','Can you provide ')}\n   [Source: {g.get('field','')} = BLACK]"
            for i, g in enumerate([g for g in gaps if g.get('priority') == 'HIGH'][:8])
        ) or "1. Can you provide full financial statements for FY2024 and FY2023?\n2. What is your recurring vs transactional revenue split?"

        return f"""## Information Gaps & Next Steps

### 12.1 Critical Information Gaps (resolve before IC)

| Field / Area | Gap Description | Blocks IC? | Suggested Action |
|-------------|-----------------|-----------|-----------------|
{critical_rows}

### 12.2 Important Gaps (resolve during DD)

| Field / Area | Gap Description | Suggested Action |
|-------------|-----------------|-----------------|
{medium_rows}

### 12.3 BLACK-Rated Metrics

| Metric | Notes |
|--------|-------|
{black_rows}

### 12.4 Recommended DD Workstreams

| Work Stream | Focus | Priority |
|-------------|-------|----------|
| Financial (QoE) | Addback validation, WC, revenue quality | HIGH |
| Commercial | Customer refs, market size, competitive position | HIGH |
| Legal | Title, contracts, IP, employment | HIGH |
| Operational | Process mapping, systems, management | MEDIUM |
| Tax | Structure, deferred tax, HMRC | MEDIUM |
| HR & People | Key person risk, culture, retention | MEDIUM |

### 12.5 Immediate Next Steps

| Action | Owner | Deadline |
|--------|-------|----------|
| Management meeting | Deal lead | +5 days |
| Issue information request list | Deal lead | +5 days |
| Appoint legal counsel | TBD | +7 days |
| Appoint QoE provider | TBD | +7 days |
{next_steps}

### 12.6 Questions for Management

{mgmt_qs}

_This memo was generated by Agent 3b v0.1-MVP. All assumptions must be verified by a human analyst before IC presentation._"""
