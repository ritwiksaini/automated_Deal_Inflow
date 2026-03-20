"""
Agent 3a — IC Write-Up: Acquisition Deals
Generates a first-pass acquisition IC memorandum in Markdown from Agent 2a output.
"""
import json
import re
import datetime
import os
from pathlib import Path


class Agent3aAcquisition:
    CRITICAL_FIELDS = [
        "revenue_gbp", "ebitda_gbp", "entry_multiple", "dscr_post_acquisition",
        "customer_concentration", "single_contract_dependency",
        "founder_essential", "geographic_fit"
    ]

    SATISFACTION_EMOJI = {
        "STRICT": "✅", "MODERATE": "🟡", "FAIL": "🔴", "BLACK": "⬛",
        "PASS": "✅", "N/A": "—"
    }

    def __init__(self, base_dir: str):
        self.base_dir = Path(base_dir)
        self.log_entries = []

    # ------------------------------------------------------------------
    def run(self, agent2_handoff: dict, scorecard_path: str = None) -> str:
        self._log("WRITEUP_STARTED", "Beginning acquisition IC memo generation")

        if agent2_handoff.get("deal_type") == "investment":
            raise ValueError("Incorrect routing: deal_type is 'investment'. Route to Agent 3b.")

        company = agent2_handoff.get("company_name", "Unknown Company")
        deal_id = agent2_handoff.get("deal_id", "UNKNOWN")
        metrics = agent2_handoff.get("metrics", {})
        constraints = agent2_handoff.get("constraints", {})
        assessment = agent2_handoff.get("overall_assessment", {})
        gaps = agent2_handoff.get("research_gaps", [])
        notes = agent2_handoff.get("supplementary_notes", {})
        fin_quality = agent2_handoff.get("financial_data_quality", {})

        recommendation = self._derive_recommendation(assessment)
        sections = []

        sections.append(self._cover_page(company, deal_id, agent2_handoff))
        sections.append(self._exec_summary(company, metrics, constraints, assessment, recommendation, notes))
        sections.append(self._transaction_overview(company, metrics, constraints, notes))
        sections.append(self._acquirer_overview(metrics, assessment))
        sections.append(self._target_overview(company, metrics, constraints, notes, fin_quality))
        sections.append(self._market_context(metrics, notes))
        sections.append(self._strategic_rationale(company, metrics, assessment, notes))
        sections.append(self._synergies(metrics, notes))
        sections.append(self._valuation(metrics, assessment))
        sections.append(self._financing(metrics))
        sections.append(self._due_diligence(gaps, metrics))
        sections.append(self._risk_factors(metrics, constraints))
        sections.append(self._integration_plan(metrics))
        sections.append(self._stakeholders())
        sections.append(self._alternatives())
        sections.append(self._recommendation_section(recommendation, assessment, metrics, gaps))
        sections.append(self._appendix(gaps, metrics, constraints))

        memo = "\n\n---\n\n".join(sections)

        # Save
        out_dir = self.base_dir / "writeups" / deal_id
        out_dir.mkdir(parents=True, exist_ok=True)
        date_str = datetime.date.today().strftime("%Y-%m-%d")
        safe_name = re.sub(r'[^a-zA-Z0-9_\-]', '_', company)
        out_path = out_dir / f"{safe_name}_acquisition_memo_{date_str}.md"

        # Collision handling
        if out_path.exists():
            counter = 2
            while (out_dir / f"{safe_name}_acquisition_memo_{date_str}_{counter}.md").exists():
                counter += 1
            out_path = out_dir / f"{safe_name}_acquisition_memo_{date_str}_{counter}.md"

        out_path.write_text(memo, encoding="utf-8")
        self._log("WRITEUP_COMPLETED", f"Saved to {out_path}")

        return str(out_path)

    # ------------------------------------------------------------------
    # Recommendation logic
    # ------------------------------------------------------------------
    def _derive_recommendation(self, assessment: dict) -> str:
        critical_fails = assessment.get("critical_fails", [])
        fail_count = assessment.get("fail_count", 0)
        strict_count = assessment.get("strict_count", 0)
        black_count = assessment.get("black_count", 0)
        total_scored = assessment.get("total_scored", 1) or 1

        if critical_fails or fail_count >= 5:
            return "DO NOT PROCEED"
        if black_count > 8:
            return "INSUFFICIENT DATA — PROCEED TO MANAGEMENT MEETING"
        if fail_count == 0 and strict_count >= total_scored * 0.6:
            return "PROCEED"
        if fail_count <= 2:
            return "PROCEED WITH CONDITIONS"
        return "PROCEED WITH CONDITIONS"

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _mv(self, metrics: dict, field: str, key: str = "extracted_value", default="(Data Gap: not provided)"):
        m = metrics.get(field, {})
        return m.get(key, default) if m else default

    def _sat(self, metrics: dict, field: str) -> str:
        return metrics.get(field, {}).get("satisfaction", "BLACK")

    def _csat(self, constraints: dict, field: str) -> str:
        return constraints.get(field, {}).get("status", "BLACK")

    def _evidence(self, metrics: dict, field: str) -> str:
        return metrics.get(field, {}).get("evidence", "No evidence available")

    def _flag(self, value) -> str:
        """Format a value; add data gap note if missing."""
        if not value or value in ("(Data Gap: not provided)", "", "null", None):
            return "(Data Gap: not provided)"
        return str(value)

    def _sat_badge(self, sat: str) -> str:
        return self.SATISFACTION_EMOJI.get(sat, "—")

    def _log(self, action: str, detail: str, severity: str = "INFO"):
        self.log_entries.append({
            "timestamp": datetime.datetime.utcnow().isoformat() + "Z",
            "action": action,
            "detail": detail,
            "severity": severity,
        })

    # ------------------------------------------------------------------
    # Sections
    # ------------------------------------------------------------------
    def _cover_page(self, company: str, deal_id: str, handoff: dict) -> str:
        date_str = datetime.date.today().strftime("%d %B %Y")
        geo = handoff.get("company_profile", {}).get("geography") or \
              handoff.get("classification", {}).get("geographic_region") or "(Data Gap)"
        return f"""# INVESTMENT MEMORANDUM
## {company} — Acquisition

```
Date:             {date_str}
Classification:   CONFIDENTIAL — NOT FOR DISTRIBUTION
Deal Reference:   {deal_id}
Deal Codename:    [TBD]

Acquirer:         The Firm
Target:           {company}
Target Geography: {geo}
Deal Type:        Acquisition (Assumption: structure to be confirmed)

Prepared by:      Agent 3a — Automated First-Pass IC Memo System v0.1-MVP
Status:           DRAFT — REQUIRES HUMAN REVIEW BEFORE IC PRESENTATION
```"""

    def _exec_summary(self, company, metrics, constraints, assessment, recommendation, notes) -> str:
        revenue = self._mv(metrics, "revenue_gbp")
        ebitda = self._mv(metrics, "ebitda_gbp")
        entry_multiple = self._mv(metrics, "entry_multiple")
        strict = assessment.get("strict_count", 0)
        moderate = assessment.get("moderate_count", 0)
        fail = assessment.get("fail_count", 0)
        black = assessment.get("black_count", 0)
        total = assessment.get("total_scored", 0)
        rationale = assessment.get("verdict_rationale", "Assessment based on available data.")
        geo = self._csat(constraints, "geographic_fit")

        reason_for_sale = ""
        if isinstance(notes, dict):
            reason_for_sale = notes.get("reason_for_sale") or notes.get("strategic_context") or ""

        return f"""## Executive Summary

{company} is a UK-based operating business presenting as a potential acquisition opportunity for the Firm, consistent with its mandate to acquire small-to-mid sized businesses with recurring revenue and technology-enabled margin expansion potential. {reason_for_sale or "(Data Gap: reason for sale not stated in source materials.)"} The proposed transaction involves the acquisition of {company} at an implied entry multiple of {self._flag(entry_multiple)} EV/EBITDA (Assumption: based on asking price and stated EBITDA where available), with headline financials of revenue {self._flag(revenue)} and EBITDA {self._flag(ebitda)}.

Of {total} evaluated criteria, {strict} scored STRICT, {moderate} MODERATE, and {fail} FAIL, with {black} criteria unable to be assessed from available materials. Geographic fit is {geo}. {rationale}

**RECOMMENDATION: {recommendation}**"""

    def _transaction_overview(self, company, metrics, constraints, notes) -> str:
        asking_price = self._mv(metrics, "entry_multiple")
        ebitda = self._mv(metrics, "ebitda_gbp")
        dscr = self._mv(metrics, "dscr_post_acquisition")

        deal_prefs = ""
        if isinstance(notes, dict):
            deal_prefs = notes.get("deal_structure_preferences") or ""

        return f"""## Transaction Overview

### 2.1 Deal Structure

The proposed transaction involves the acquisition of {company} from its current shareholders. The deal is structured as a share purchase (Assumption: structure not confirmed — to be agreed during heads of terms). {deal_prefs or "(Data Gap: deal structure preferences not stated.)"}

### 2.2 Purchase Price & Valuation

| Item | Value | Notes |
|------|-------|-------|
| Asking Price (EV) | {self._flag(asking_price)} | Implied from entry multiple |
| EBITDA (basis) | {self._flag(ebitda)} | See financial profile |
| Implied EV/EBITDA | {self._mv(metrics, "entry_multiple")} | {self._sat_badge(self._sat(metrics, "entry_multiple"))} {self._sat(metrics, "entry_multiple")} |
| Net Debt | (Data Gap: not provided) | Assume nil pending balance sheet review |
| Working Capital Adjustment | TBD | (Data Gap: WC peg not stated) |

### 2.3 Preliminary Financing Structure

| Source | Amount | % of EV | Notes |
|--------|--------|---------|-------|
| Senior Debt | TBD | ~50% | (Assumption: 50% LTV — pending lender terms) |
| Equity | TBD | ~50% | |
| Vendor Loan Note | TBD | — | (if applicable — to be negotiated) |

DSCR post-acquisition: **{self._flag(dscr)}** ({self._sat_badge(self._sat(metrics, "dscr_post_acquisition"))} {self._sat(metrics, "dscr_post_acquisition")} — threshold >1.5x)

### 2.4 Expected Timeline

| Milestone | Target | Notes |
|-----------|--------|-------|
| Indicative Offer / LOI | TBD | Subject to IC approval |
| Exclusivity Agreement | +2 weeks | (Assumption) |
| Due Diligence | +6–8 weeks | (Assumption) |
| SPA Exchange | +10 weeks | (Assumption) |
| Completion | +12 weeks | (Assumption) |
| Integration Kickoff | Day 1 post-close | |

### 2.5 Conditions Precedent

(Data Gap: conditions precedent not identified from available materials. Standard CPs — board approval, financing, clear title, material adverse change warranty — are assumed to apply.)"""

    def _acquirer_overview(self, metrics, assessment) -> str:
        strict_fields = [f for f, d in metrics.items() if d.get("satisfaction") == "STRICT"]
        fit_points = strict_fields[:3] if strict_fields else []
        fit_text = ", ".join(fit_points) if fit_points else "recurring revenue profile and market positioning"

        return f"""## Acquirer Overview

The Firm is a private equity and acquisition firm focused on acquiring small-to-mid sized operating businesses and real estate assets, with a primary geographic mandate covering the United Kingdom and selective EU markets. The Firm targets businesses generating revenue of £3m–£15m and EBITDA of £750k–£3m, with a preference for recurring revenue models, fragmented market positioning, and clear operational improvement potential.

The Firm's investment thesis centres on acquiring undermanaged businesses in fragmented sectors, professionalising their operations through systems implementation and pricing discipline, and building regional platforms via bolt-on acquisitions. Technology-enabled margin expansion is a core value creation lever across the portfolio.

This deal fits the Firm's roadmap on the basis of: {fit_text}. (Assumption: M&A history not provided — described as a growing acquisition portfolio.)"""

    def _target_overview(self, company, metrics, constraints, notes, fin_quality) -> str:
        revenue = self._mv(metrics, "revenue_gbp")
        ebitda = self._mv(metrics, "ebitda_gbp")
        rec_rev = self._mv(metrics, "recurring_revenue_pct")
        churn = self._mv(metrics, "churn_rate")
        founder_dep = self._mv(metrics, "founder_dependency_ops")

        biz_desc = ""
        mgmt = ""
        customers = ""
        if isinstance(notes, dict):
            biz_desc = notes.get("strategic_context") or notes.get("other") or ""
            mgmt = notes.get("management_team") or ""
            customers = notes.get("key_customers") or ""

        accounts_type = fin_quality.get("accounts_type", "unknown")
        period = fin_quality.get("financial_period", "not stated")

        return f"""## Target Company Overview

### 5.1 Business Description

{biz_desc or f"{company} is an operating business in the UK. (Data Gap: detailed business description not available from source materials — recommend management presentation.)"}

{f"Key customers: {customers}" if customers else "(Data Gap: key customer information not available.)"}

### 5.2 Key Financial Summary

| Metric | Value | Period | Accounts Type | Satisfaction |
|--------|-------|--------|---------------|-------------|
| Revenue | {self._flag(revenue)} | {period} | {accounts_type} | {self._sat_badge(self._sat(metrics, "revenue_gbp"))} {self._sat(metrics, "revenue_gbp")} |
| EBITDA | {self._flag(ebitda)} | {period} | | {self._sat_badge(self._sat(metrics, "ebitda_gbp"))} {self._sat(metrics, "ebitda_gbp")} |
| Entry Multiple | {self._mv(metrics, "entry_multiple")} | | | {self._sat_badge(self._sat(metrics, "entry_multiple"))} {self._sat(metrics, "entry_multiple")} |
| DSCR (post-acq) | {self._mv(metrics, "dscr_post_acquisition")} | | | {self._sat_badge(self._sat(metrics, "dscr_post_acquisition"))} {self._sat(metrics, "dscr_post_acquisition")} |
| Revenue Growth YoY | (Data Gap) | | | ⬛ BLACK |
| Net Debt / (Cash) | (Data Gap) | | | ⬛ BLACK |

### 5.3 Recurring Revenue Profile

Recurring revenue: **{self._flag(rec_rev)}** ({self._sat_badge(self._sat(metrics, "recurring_revenue_pct"))} {self._sat(metrics, "recurring_revenue_pct")} — threshold >50%)
Churn rate: **{self._flag(churn)}** ({self._sat_badge(self._sat(metrics, "churn_rate"))} {self._sat(metrics, "churn_rate")} — threshold <10%)
Cashflow predictability: **{self._mv(metrics, "cashflow_predictability")}** ({self._sat_badge(self._sat(metrics, "cashflow_predictability"))} {self._sat(metrics, "cashflow_predictability")})

### 5.4 Management Team

{mgmt or "(Data Gap: management team details not available from source materials.)"}

Founder dependency (ops): **{self._flag(founder_dep)}** ({self._sat_badge(self._sat(metrics, "founder_dependency_ops"))} {self._sat(metrics, "founder_dependency_ops")})
Founder essential to operations: **{self._mv(metrics, "founder_essential")}** ({self._sat_badge(self._sat(metrics, "founder_essential"))} {self._sat(metrics, "founder_essential")})

### 5.5 Ownership Structure

(Data Gap: ownership structure not confirmed from source materials.)"""

    def _market_context(self, metrics, notes) -> str:
        industry = self._mv(metrics, "industry_trajectory")
        fragmentation = self._mv(metrics, "market_fragmentation")
        reg = self._mv(metrics, "regulatory_exposure")

        return f"""## Market & Industry Context

### 6.1 Industry Overview

Industry trajectory: **{self._flag(industry)}** ({self._sat_badge(self._sat(metrics, "industry_trajectory"))} {self._sat(metrics, "industry_trajectory")})
{self._evidence(metrics, "industry_trajectory")}

(Data Gap: independent market sizing and growth forecast not available. Commission independent industry research prior to IC.)

### 6.2 Competitive Landscape

Market fragmentation: **{self._flag(fragmentation)}** ({self._sat_badge(self._sat(metrics, "market_fragmentation"))} {self._sat(metrics, "market_fragmentation")})
{self._evidence(metrics, "market_fragmentation")}

(Data Gap: detailed competitive landscape mapping not completed. Recommend independent competitor analysis prior to IC.)

### 6.3 Regulatory Environment

Regulatory exposure: **{self._flag(reg)}** ({self._sat_badge(self._sat(metrics, "regulatory_exposure"))} {self._sat(metrics, "regulatory_exposure")})
{self._evidence(metrics, "regulatory_exposure")}"""

    def _strategic_rationale(self, company, metrics, assessment, notes) -> str:
        strict_fields = [f for f, d in metrics.items() if d.get("satisfaction") == "STRICT"]
        fail_fields = [f for f, d in metrics.items() if d.get("satisfaction") == "FAIL"]
        tech = self._mv(metrics, "tech_enabled_margin_expansion")
        platform = self._mv(metrics, "platform_or_bolt_on_potential")

        drivers = []
        if "recurring_revenue_pct" in strict_fields:
            drivers.append(f"**Recurring revenue base** — {self._evidence(metrics, 'recurring_revenue_pct')}")
        if "platform_or_bolt_on_potential" in strict_fields:
            drivers.append(f"**Platform / bolt-on potential** — {self._evidence(metrics, 'platform_or_bolt_on_potential')}")
        if "undermanaged_flag" in strict_fields:
            drivers.append(f"**Operational improvement thesis** — {self._evidence(metrics, 'undermanaged_flag')}")
        if not drivers:
            drivers.append("(Data Gap: insufficient STRICT-rated metrics to anchor strategic rationale — additional data required)")

        drivers_text = "\n".join(f"- {d}" for d in drivers)

        return f"""## Strategic Rationale

### 7.1 Primary Strategic Drivers

{drivers_text}

### 7.2 Strategic Fit

This acquisition {"aligns" if not fail_fields else "partially aligns"} with the Firm's stated mandate. Platform logic: **{self._flag(platform)}**. Technology-enabled margin expansion opportunity: **{self._flag(tech)}**.

### 7.3 Counterfactual — What If We Do Not Proceed

(Assumption: competitive process not confirmed from source materials.) If the Firm does not proceed, {company} may be acquired by a regional or national competitor, potentially strengthening a rival platform. The organic cost of replicating this revenue base and customer network is estimated to be materially higher than the implied acquisition price. (Assumption)

### 7.4 Build vs. Buy vs. Partner

(Assumption: formal build/buy/partner analysis not prepared at this stage.) The preliminary view is that acquisition is the preferred route, as it delivers operational control and immediate recurring revenue — central to the Firm's margin improvement thesis. A partnership structure would not deliver the necessary operational leverage."""

    def _synergies(self, metrics, notes) -> str:
        pricing_sat = self._sat(metrics, "pricing_discipline")
        undermanaged_sat = self._sat(metrics, "undermanaged_flag")

        return f"""## Synergies & Value Creation

> Synergy estimates at this stage are preliminary and have not been validated through detailed financial modelling or management engagement. All figures below are indicative only.

### 8.1 Revenue Synergies

| Synergy | Year 1 (£k) | Year 2 (£k) | Year 3 (£k) | Basis |
|---------|------------|------------|------------|-------|
| Pricing discipline uplift | TBD | TBD | TBD | (Assumption: 3–5% price increase if pricing_discipline = {pricing_sat}) |
| Contract renewal optimisation | TBD | TBD | TBD | (Data Gap: contract renewal terms not available) |
| New market / cross-sell | TBD | TBD | TBD | (Data Gap: portfolio cross-sell not assessed) |

### 8.2 Cost Synergies

| Synergy | Year 1 (£k) | Year 2 (£k) | Year 3 (£k) | Basis |
|---------|------------|------------|------------|-------|
| Management reporting / MI | — | TBD | TBD | (Assumption: CFO / FD hire offset by efficiency gains) |
| Systems implementation | — | TBD | TBD | (Assumption: ERP/CRM payback from Year 2) |
| Procurement | TBD | TBD | TBD | (Data Gap: cost base breakdown not available) |

{"The business exhibits clear characteristics of an undermanaged operation. The Firm's standard playbook — management reporting, pricing discipline, systems implementation — is expected to yield material EBITDA margin improvement. Conservative target: 3–5 percentage points over 24 months. (Assumption)" if undermanaged_sat == "STRICT" else "(Data Gap: operational detail insufficient to model cost synergies at this stage.)"}

### 8.3 One-Time Costs to Achieve Synergies

| Item | Estimated Cost (£k) | Timing |
|------|---------------------|--------|
| Systems implementation (ERP/CRM) | 50–150 | Year 1 (Assumption) |
| Management hires | 30–80 | Year 1 (Assumption) |
| Integration advisory | 20–50 | Year 1–2 (Assumption) |

### 8.4 NPV of Synergies

(Data Gap: Full DCF-based synergy NPV requires financial model not prepared at this stage. Pending due diligence and financial modelling.)"""

    def _valuation(self, metrics, assessment) -> str:
        entry = self._mv(metrics, "entry_multiple")
        revenue = self._mv(metrics, "revenue_gbp")
        ebitda = self._mv(metrics, "ebitda_gbp")
        entry_sat = self._sat(metrics, "entry_multiple")

        return f"""## Valuation & Financial Analysis

### 9.1 Entry Valuation

| Metric | Value | Assessment | Threshold |
|--------|-------|------------|-----------|
| EV (Asking Price) | (Data Gap: derive from multiple × EBITDA) | — | — |
| EV/EBITDA (Entry Multiple) | {self._flag(entry)} | {self._sat_badge(entry_sat)} {entry_sat} | <6x = STRICT |
| EV/Revenue | (Derived) | — | — |
| Revenue | {self._flag(revenue)} | {self._sat_badge(self._sat(metrics, "revenue_gbp"))} {self._sat(metrics, "revenue_gbp")} | £3m–£15m |
| EBITDA | {self._flag(ebitda)} | {self._sat_badge(self._sat(metrics, "ebitda_gbp"))} {self._sat(metrics, "ebitda_gbp")} | £750k–£3m |

### 9.2 Illustrative Returns

```
(Assumption: Returns analysis below is illustrative only. A full LBO model is required for IC.)

Assumed hold period:        5 years
Assumed leverage:           ~50% LTV
Assumed exit multiple:      Same as entry (conservative)
Gross MOIC (illustrative):  2.0x–3.5x (Assumption)
Gross IRR (illustrative):   20%–35% (Assumption)
```

### 9.3 Sensitivity Analysis

| Scenario | Revenue | EBITDA Margin | Entry Multiple | IRR (est.) |
|----------|---------|---------------|----------------|------------|
| Bear | –10% vs. plan | –2pp | As stated | ~15% (Assumption) |
| Base | Plan | Plan | As stated | ~25% (Assumption) |
| Bull | +10% vs. plan | +3pp | As stated | ~35% (Assumption) |

### 9.4 Comparable Transactions

(Data Gap: No precedent transaction data available. Recommend comparable transaction analysis for UK {assessment.get("sector", "[sector]")} SME market prior to IC.)"""

    def _financing(self, metrics) -> str:
        dscr = self._mv(metrics, "dscr_post_acquisition")
        dscr_sat = self._sat(metrics, "dscr_post_acquisition")

        return f"""## Financing Structure

### 10.1 Sources & Uses (Indicative)

| Sources | £k | % | Uses | £k | % |
|---------|----|----|------|----|---|
| Senior Debt | TBD | ~50% | Acquisition Price | TBD | ~90% |
| Equity | TBD | ~50% | Transaction Costs | TBD | ~5% |
| Vendor Loan Note | — | — | Working Capital | TBD | ~5% |
| **Total** | **TBD** | **100%** | **Total** | **TBD** | **100%** |

(Assumption: Financing structure is indicative. Terms to be confirmed with lenders during due diligence.)

### 10.2 DSCR Analysis

Post-acquisition DSCR: **{self._flag(dscr)}** ({self._sat_badge(dscr_sat)} {dscr_sat} — threshold >1.5x)

{"(Assumption: DSCR calculated using standard assumptions — 50% LTV, 7.5% interest, 5-year amortisation. Actual terms to be confirmed with lenders.)" if dscr_sat == "BLACK" else self._evidence(metrics, "dscr_post_acquisition")}

### 10.3 Balance Sheet Impact

(Data Gap: Pro forma consolidated balance sheet analysis not possible without acquirer's current financials and full target balance sheet. Complete during financial due diligence.)"""

    def _due_diligence(self, gaps, metrics) -> str:
        high_gaps = [g for g in gaps if g.get("priority") == "HIGH"]
        blocking = [g for g in gaps if g.get("blocks_ic_writeup")]

        gap_rows = "\n".join(
            f"| {'⚠️ ' if g.get('blocks_ic_writeup') else ''}{g.get('field','')} | {g.get('priority','')} | {g.get('gap_description','')} | {g.get('suggested_action','')} |"
            for g in high_gaps[:10]
        ) or "| — | — | No HIGH priority gaps identified | — |"

        return f"""## Due Diligence Summary

### 11.1 Work Streams

| Work Stream | Status | Key Focus Areas |
|-------------|--------|-----------------|
| Financial & Accounting | Not commenced | QoE, addback validation, WC normalisation |
| Legal & Structural | Not commenced | Title, contracts, IP, employment, litigation |
| Tax | Not commenced | Structure optimisation, HMRC position |
| Commercial & Market | Not commenced | Customer references, market size, competition |
| Operational & IT | Not commenced | Systems audit, process mapping, integration readiness |
| HR & People | Not commenced | Key person risk, culture, employment contracts |

### 11.2 Outstanding Items (HIGH Priority)

| Field / Topic | Priority | Gap Description | Suggested Action |
|--------------|----------|-----------------|-----------------|
{gap_rows}

{"⚠️ **Blocking gaps** (must resolve before IC): " + ", ".join(g.get("field","") for g in blocking) if blocking else "No blocking gaps identified from available data."}"""

    def _risk_factors(self, metrics, constraints) -> str:
        rows = []
        for field, data in metrics.items():
            sat = data.get("satisfaction", "BLACK")
            if sat == "FAIL":
                rating = "H"
            elif sat == "MODERATE" and data.get("boundary"):
                rating = "H"
            elif sat == "MODERATE":
                rating = "M"
            elif sat == "BLACK":
                rating = "M"
            else:
                rating = "L"

            evidence = data.get("evidence", "")
            rows.append(f"| {field.replace('_', ' ').title()} | {rating} | {evidence[:80] if evidence else '—'} | Review during DD |")

        # Add mandatory risks
        mandatory = [
            ("Integration complexity", "M", "SME acquisition — expect cultural adjustment period", "100-day plan; dedicated integration manager"),
            ("Leverage / financial risk", "M" if self._sat(metrics, "dscr_post_acquisition") != "STRICT" else "L", "DSCR " + str(self._mv(metrics, "dscr_post_acquisition") or "N/A"), "Conservative LTV; cash sweep mechanism"),
            ("Market / macro", "M", "External macro conditions may affect SME performance", "Diversified customer base; recurring revenue buffer"),
        ]
        for r in mandatory:
            rows.append(f"| {r[0]} | {r[1]} | {r[2]} | {r[3]} |")

        table = "\n".join(rows[:20])  # cap for readability

        return f"""## Risk Factors & Mitigants

> FAIL-rated metrics from the scorecard = HIGH risk. MODERATE = MEDIUM. STRICT = LOW. BLACK (unknown) = MEDIUM by default.

| Risk Factor | Rating (H/M/L) | Evidence / Basis | Mitigant |
|-------------|----------------|-----------------|----------|
{table}

**Note on BLACK-rated metrics:** The following risks could not be assessed from available materials and are rated MEDIUM by default. Due diligence must resolve these before IC: {", ".join(f for f, d in metrics.items() if d.get("satisfaction") == "BLACK") or "None"}."""

    def _integration_plan(self, metrics) -> str:
        founder_sat = self._sat(metrics, "founder_essential")
        systems_sat = self._sat(metrics, "systems_maturity")

        return f"""## Integration Plan Overview

### 13.1 Governance

Integration Steering Committee: Acquirer senior leadership + target CEO + integration manager (Assumption)
Integration Manager: To be appointed
Meeting cadence: Weekly (Days 1–90); fortnightly thereafter

### 13.2 Integration Phases

| Phase | Timing | Priorities |
|-------|--------|------------|
| Day 1 | Completion +24h | Employee comms, IT security, customer notification, banking/payroll |
| 30 Days | Month 1 | Management reporting live; quick win identification; key account review |
| 100 Days | Months 1–3 | Finance integration; pricing review; management hire scoped; operational baseline |
| 12 Months | Year 1 | {"Systems implementation (ERP/CRM)" if systems_sat == "STRICT" else "Systems review"}; margin improvement programme |
| 24–36 Months | Years 2–3 | Full integration; platform build; bolt-on identification |

### 13.3 Key Talent Retention

{"Given high founder dependency, talent retention is a HIGH priority. Proposed: earn-out / equity rollover to incentivise founder through transition. (Assumption — to be negotiated)" if founder_sat == "FAIL" else "Founder dependency is manageable. Standard retention packages proposed for key management. (Assumption)"}"""

    def _stakeholders(self) -> str:
        return """## Stakeholder Considerations

| Stakeholder | Key Concern | Proposed Approach |
|-------------|-------------|-------------------|
| Acquirer Board | Returns, risk, strategic fit | IC memo + financial model |
| Target shareholders / founder | Valuation, legacy, staff welfare | Vendor meeting; earn-out discussion |
| Target employees | Job security, culture change | Day 1 all-hands; retention packages |
| Key customers | Continuity, service quality | Senior leadership visits within 30 days |
| Key suppliers | Contract continuity | Notify within 30 days; confirm terms |
| HMRC / regulatory | Structure, approvals | Tax advisors; regulatory counsel |
| Lenders | Security, covenants | Lender presentations post-IC approval |
| Media / PR | Deal announcement | Agree press release; announce only if required |"""

    def _alternatives(self) -> str:
        return """## Alternatives Considered

### 15.1 Alternative Acquisition Targets
(Data Gap: A formal alternatives analysis has not been prepared at this stage. Recommended before final IC approval.)

### 15.2 Organic Growth Alternative
Organic replication of this market position would require significant time and capital investment to build a comparable contracted customer base and regional reputation. Acquisition represents a materially faster and lower-risk path to deployment of the Firm's operational playbook. (Assumption)

### 15.3 Partnership / JV Alternative
A partnership structure would provide market access without full capital deployment but would not deliver operational control or the margin improvement opportunity central to the Firm's thesis. Full acquisition is the preferred structure. (Assumption)"""

    def _recommendation_section(self, recommendation, assessment, metrics, gaps) -> str:
        rationale = assessment.get("verdict_rationale", "Based on available data.")
        critical_fails = assessment.get("critical_fails", [])
        fail_metrics = [f for f, d in metrics.items() if d.get("satisfaction") == "FAIL"]
        high_gaps = [g for g in gaps if g.get("priority") == "HIGH"]

        conditions = ""
        if "CONDITIONS" in recommendation:
            condition_list = "\n".join(
                f"{i+1}. Resolve FAIL rating on **{f}**: {metrics.get(f, {}).get('evidence', 'see scorecard')}"
                for i, f in enumerate(fail_metrics[:5])
            )
            conditions = f"\n\n**Conditions precedent to proceeding:**\n{condition_list or 'No specific conditions identified — review scorecard.'}"

        next_steps = "\n".join(
            f"| {g.get('field','')} | Deal lead | +10 days | {g.get('suggested_action','')} |"
            for g in high_gaps[:5]
        ) or "| Engage broker for management meeting | Deal lead | +5 days | |"

        return f"""## Recommendation & Next Steps

### 16.1 Recommendation

**RECOMMENDATION: {recommendation}**

{rationale}{conditions}

### 16.2 Immediate Next Steps

| Action | Owner | Deadline | Notes |
|--------|-------|----------|-------|
| Engage broker / vendor for management meeting | Deal lead | +5 days | |
| Submit indicative offer / NBO | Deal lead | +10 days | Subject to IC approval |
| Appoint legal counsel | TBD | +5 days | |
| Appoint financial DD provider (QoE) | TBD | +5 days | |
{next_steps}

### 16.3 Decision Required

The Investment Committee is requested to:
1. **APPROVE / REJECT / DEFER** proceeding to management meeting and indicative offer.
2. Authorise a due diligence budget (Assumption: £50k–£100k estimated from deal size).
3. Confirm any conditions under which the deal may proceed to binding offer stage."""

    def _appendix(self, gaps, metrics, constraints) -> str:
        critical_gaps = [g for g in gaps if g.get("blocks_ic_writeup") or g.get("priority") == "HIGH"]
        medium_gaps = [g for g in gaps if g.get("priority") == "MEDIUM"]
        black_metrics = [(f, d) for f, d in metrics.items() if d.get("satisfaction") == "BLACK"]
        black_constraints = [(f, d) for f, d in constraints.items() if d.get("status") == "BLACK"]

        critical_rows = "\n".join(
            f"| {'⚠️ ' if g.get('blocks_ic_writeup') else ''}{g.get('field','')} | {g.get('gap_description','')} | {'YES' if g.get('blocks_ic_writeup') else 'No'} | {g.get('suggested_action','')} |"
            for g in critical_gaps
        ) or "| — | No critical gaps | — | — |"

        medium_rows = "\n".join(
            f"| {g.get('field','')} | {g.get('gap_description','')} | {g.get('suggested_action','')} |"
            for g in medium_gaps
        ) or "| — | No medium gaps | — |"

        black_rows = "\n".join(
            f"| {f} | {d.get('notes','—')[:60]} |"
            for f, d in black_metrics
        ) or "| — | No BLACK metrics |"

        return f"""## Appendix: Outstanding Research & Information Gaps

### A. Critical Gaps (resolve before IC)

| Field / Area | Gap Description | Blocks IC? | Suggested Action |
|-------------|-----------------|-----------|-----------------|
{critical_rows}

### B. Important Gaps (resolve during DD)

| Field / Area | Gap Description | Suggested Action |
|-------------|-----------------|-----------------|
{medium_rows}

### C. BLACK-Rated Metrics Summary

| Metric | Notes |
|--------|-------|
{black_rows}

### D. Assumptions Register

All `(Assumption)` tags in this memo indicate values or structures not confirmed from source materials. Key assumptions:
1. Deal structure: share purchase (to be confirmed)
2. Financing: 50% LTV, 7.5% interest, 5-year amortisation
3. Exit multiple: same as entry (conservative)
4. Timeline: indicative — 12 weeks to close
5. Integration costs: £100k–£280k (pending operational DD)

_This memo was generated by Agent 3a v0.1-MVP. All assumptions must be verified by a human analyst before IC presentation._"""
