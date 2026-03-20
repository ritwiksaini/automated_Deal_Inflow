"""
Orchestrator — Pipeline Coordinator
Coordinates Agent 1 through 3, manages HITL, master log, QC, and delivery.
"""
import json
import datetime
import os
import re
import sys
from pathlib import Path

from agents.agent1_ingest import Agent1Ingestor
from agents.agent2a_extract import Agent2aExtractor
from agents.agent2b_scorecard import Agent2bScorecard
from agents.agent3a_acquisition import Agent3aAcquisition
from agents.agent3b_investment import Agent3bInvestment


class Orchestrator:
    CRITICAL_FIELDS = [
        "revenue_gbp", "ebitda_gbp", "entry_multiple", "dscr_post_acquisition",
        "customer_concentration", "single_contract_dependency",
        "founder_essential", "geographic_fit"
    ]

    def __init__(self, base_dir: str, config: dict = None):
        self.base_dir = Path(base_dir)
        self.config = self._load_config(config)
        self.master_log = []
        self.state = {}

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------
    def run_pipeline(self, file_paths: list) -> dict:
        deal_id = self._assign_deal_id()
        run_id = f"RUN-{deal_id}-001"

        self._init_state(deal_id, run_id, file_paths)
        self._orch_log("PIPELINE_STARTED", f"Files: {[os.path.basename(f) for f in file_paths]}")
        self._save_state()

        try:
            # STEP 1: Agent 1
            self._update_step("AGENT1")
            a1_handoff = self._run_agent1(file_paths)
            self._save_state()

            # STEP 2: HITL resolution (post-Agent 1)
            self._update_step("HITL_RESOLUTION")
            self._resolve_hitl(a1_handoff.get("human_loop_triggers", []))
            self._save_state()

            # STEP 3: Agent 2a
            self._update_step("AGENT2A")
            a2_handoff = self._run_agent2a(a1_handoff)
            self._save_state()

            # STEP 3b: Resolve Agent 2a HITL
            self._resolve_hitl(a2_handoff.get("human_loop_triggers", []))

            # STEP 4: Agent 2b
            self._update_step("AGENT2B")
            scorecard_path = self._run_agent2b(a2_handoff)
            self._save_state()

            # STEP 5: Routing
            self._update_step("ROUTING")
            deal_type = self._route(a2_handoff)
            self._save_state()

            # STEP 6: Agent 3
            self._update_step("AGENT3")
            writeup_path = self._run_agent3(deal_type, a2_handoff, scorecard_path)
            self._save_state()

            # STEP 7: QC
            self._update_step("QC")
            qc_results = self._quality_check(a2_handoff, scorecard_path, writeup_path)
            self._save_state()

            # STEP 8: Delivery
            self._update_step("DELIVERY")
            gap_report = self._compile_gap_report(a2_handoff)
            self._finalize(qc_results, gap_report)

        except KeyboardInterrupt:
            self._orch_log("PIPELINE_INTERRUPTED", "User interrupted pipeline", "WARNING")
            self.state["status"] = "partial"
        except Exception as e:
            self._orch_log("PIPELINE_FAILED", str(e), "CRITICAL")
            self.state["status"] = "failed"
            self.state["agent_errors"].append(str(e))
            self._save_master_log()
            self._notify_failure(str(e))
            raise

        self._save_master_log()
        return self.state

    # ------------------------------------------------------------------
    # Step implementations
    # ------------------------------------------------------------------
    def _run_agent1(self, file_paths):
        self._orch_log("AGENT_INVOKED", "agent1", "INFO")
        agent = Agent1Ingestor(str(self.base_dir))

        # Copy files to intake
        deal_id = self.state["deal_id"]
        intake_dir = self.base_dir / "intake" / deal_id / "original"
        intake_dir.mkdir(parents=True, exist_ok=True)

        import shutil
        copied_paths = []
        for fp in file_paths:
            if os.path.exists(fp):
                dest = intake_dir / Path(fp).name
                shutil.copy2(fp, dest)
                copied_paths.append(str(dest))
            else:
                copied_paths.append(fp)

        try:
            handoff = agent.run(copied_paths, deal_id, self.state["run_id"])
        except Exception as e:
            self._orch_log("AGENT1_FAILED", str(e), "CRITICAL")
            self.state["status"] = "failed"
            self._notify_failure(f"Agent 1 failed: {e}")
            raise

        # Save handoff
        out_path = self.base_dir / "extracted" / deal_id / "agent1_handoff.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(handoff, indent=2))
        self.state["outputs"]["agent1_handoff_path"] = str(out_path)
        self.state["agents_executed"].append("agent1")
        self.state["completed_steps"].append("AGENT1")

        # Merge logs
        for entry in handoff.get("log_entries", []):
            self.master_log.append({**entry, "agent": "agent1"})

        self._orch_log("AGENT_COMPLETED", f"agent1 — handoff saved to {out_path}")
        return handoff

    def _run_agent2a(self, a1_handoff):
        self._orch_log("AGENT_INVOKED", "agent2a")
        agent = Agent2aExtractor(str(self.base_dir))

        try:
            handoff = agent.run(a1_handoff)
        except Exception as e:
            self._orch_log("AGENT2A_FAILED", str(e), "CRITICAL")
            raise

        deal_id = self.state["deal_id"]
        out_path = self.base_dir / "extracted" / deal_id / "agent2_handoff.json"
        out_path.write_text(json.dumps(handoff, indent=2))
        self.state["outputs"]["agent2_handoff_path"] = str(out_path)

        # Also save flat criteria
        criteria_path = self.base_dir / "extracted" / deal_id / "investment_criteria.json"
        criteria_path.write_text(json.dumps(handoff.get("metrics", {}), indent=2))

        self.state["agents_executed"].append("agent2a")
        self.state["completed_steps"].append("AGENT2A")

        for entry in handoff.get("log_entries", []):
            self.master_log.append({**entry, "agent": "agent2a"})

        # Log verdict
        verdict = handoff.get("overall_assessment", {}).get("preliminary_verdict", "UNKNOWN")
        self._orch_log("PRELIMINARY_VERDICT_RECEIVED", f"Verdict: {verdict}")

        if verdict == "LIKELY FAIL" and self.config.get("on_likely_fail") == "halt_and_notify":
            print("\n⚠️  PRELIMINARY ASSESSMENT: LIKELY FAIL")
            print(f"Rationale: {handoff.get('overall_assessment',{}).get('verdict_rationale','')}")
            try:
                response = input("Proceed with scorecard and memo, or halt? (P=Proceed / H=Halt): ").strip().upper()
            except EOFError:
                response = "P"
            if response == "H":
                raise SystemExit("Pipeline halted by user after LIKELY FAIL verdict.")

        # Normalise: expose criteria as 'metrics' for Agent 3 compatibility
        if "criteria" in handoff and "metrics" not in handoff:
            handoff["metrics"] = handoff["criteria"]
        # Normalise deal_type key
        if "deal_type_confirmed" in handoff and "deal_type" not in handoff:
            handoff["deal_type"] = handoff["deal_type_confirmed"]
        # Expose supplementary notes placeholder if missing
        if "supplementary_notes" not in handoff:
            handoff["supplementary_notes"] = {}
        # Store company name in state
        self.state["company_name"] = handoff.get("company_name")

        self._orch_log("AGENT_COMPLETED", f"agent2a — handoff saved")
        return handoff

    def _run_agent2b(self, a2_handoff):
        self._orch_log("AGENT_INVOKED", "agent2b")
        agent = Agent2bScorecard(str(self.base_dir))

        scorecard_path = None
        try:
            scorecard_path = agent.run(a2_handoff)
            # Ensure absolute path
            if scorecard_path and not os.path.isabs(scorecard_path):
                scorecard_path = str(self.base_dir / scorecard_path)
            self.state["outputs"]["scorecard_path"] = scorecard_path
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            self._orch_log("AGENT2B_FAILED", f"Scorecard failed: {e}\n{tb}", "WARNING")
            print(f"⚠️  Agent 2b error: {e}")

        self.state["agents_executed"].append("agent2b")
        self.state["completed_steps"].append("AGENT2B")
        for entry in getattr(agent, 'log_entries', []):
            self.master_log.append({**entry, "agent": "agent2b"})

        self._orch_log("AGENT_COMPLETED", f"agent2b — scorecard: {scorecard_path}")
        return scorecard_path

    def _route(self, a2_handoff):
        deal_type = a2_handoff.get("deal_type") or a2_handoff.get("deal_type_confirmed")
        if not deal_type or deal_type not in ("acquisition", "investment"):
            # Ask human
            print("\n⏸  PIPELINE PAUSED — ROUTING DECISION REQUIRED")
            print(f"[HITL-ROUTE] Deal type could not be confirmed from Agent 2a output.")
            print("  (A) Acquisition memo")
            print("  (B) Investment memo")
            try:
                response = input("→ Enter selection (A/B): ").strip().upper()
            except EOFError:
                response = "A"
                print("→ Non-interactive mode — defaulting to: A (Acquisition)")
            deal_type = "acquisition" if response == "A" else "investment"
            a2_handoff["deal_type"] = deal_type
            self._orch_log("HITL_RESOLVED", f"Deal type confirmed by human: {deal_type}")

        self.state["deal_type_confirmed"] = deal_type
        self._orch_log("DEAL_TYPE_ROUTED", f"deal_type: {deal_type} → Agent 3{'a' if deal_type == 'acquisition' else 'b'}")
        self.state["completed_steps"].append("ROUTING")
        return deal_type

    def _run_agent3(self, deal_type, a2_handoff, scorecard_path):
        agent_id = "agent3a" if deal_type == "acquisition" else "agent3b"
        self._orch_log("AGENT_INVOKED", agent_id)

        if deal_type == "acquisition":
            agent = Agent3aAcquisition(str(self.base_dir))
        else:
            agent = Agent3bInvestment(str(self.base_dir))

        try:
            writeup_path = agent.run(a2_handoff, scorecard_path)
            self.state["outputs"]["writeup_path"] = writeup_path
        except Exception as e:
            self._orch_log(f"{agent_id.upper()}_FAILED", str(e), "CRITICAL")
            raise

        self.state["agents_executed"].append(agent_id)
        self.state["completed_steps"].append("AGENT3")
        for entry in getattr(agent, 'log_entries', []):
            self.master_log.append({**entry, "agent": agent_id})

        self._orch_log("AGENT_COMPLETED", f"{agent_id} — memo: {writeup_path}")

        # Back-fill memo path into master tracker's last row
        self._update_master_memo_path(a2_handoff, writeup_path)

        return writeup_path

    # ------------------------------------------------------------------
    # HITL management
    # ------------------------------------------------------------------
    def _resolve_hitl(self, triggers: list):
        if not triggers:
            return

        blocking = [t for t in triggers if t.get("trigger_type") in (
            "CORRUPT_FILE", "UNRECOGNIZED_FORMAT", "ENCRYPTED_FILE",
            "AMBIGUOUS_DEAL_TYPE", "MULTIPLE_COMPANIES"
        )]
        important = [t for t in triggers if t not in blocking and
                     t.get("trigger_type") not in ("FORMAT_MISMATCH", "EMPTY_SHEET", "CHART_DETECTED")]
        informational = [t for t in triggers if t not in blocking and t not in important]

        # Auto-resolve informational
        for t in informational:
            t["resolved"] = True
            t["resolution"] = "AUTO: informational — logged, no action required"
            self._orch_log("HITL_RESOLVED", f"Auto-resolved informational: {t.get('trigger_type')}")

        # Present blocking + important together
        if blocking or important:
            print("\n" + "═" * 60)
            print("  ⏸  PIPELINE PAUSED — YOUR INPUT REQUIRED")
            print("═" * 60)

            if blocking:
                print("\n🔴 BLOCKING — Pipeline cannot continue until resolved:\n")
                for t in blocking:
                    self._present_trigger(t)
                    response = input("→ Enter selection or answer: ").strip()
                    t["resolved"] = True
                    t["resolution"] = response
                    t["resolved_at"] = datetime.datetime.utcnow().isoformat() + "Z"
                    self.state["hitl_resolved"].append(t)
                    self._orch_log("HITL_RESOLVED", f"{t.get('trigger_id','')}: {response}")

            if important:
                print("\n🟡 IMPORTANT — Please respond (or press Enter to proceed with default):\n")
                for t in important:
                    self._present_trigger(t)
                    try:
                        response = input("→ Enter selection or press Enter for default: ").strip()
                    except EOFError:
                        response = ""
                    if not response:
                        response = "AUTO: proceeded with default assumption"
                        self._orch_log("HITL_TIMEOUT_AUTO_PROCEED", f"No response — auto-proceeded for {t.get('trigger_type')}")
                    t["resolved"] = True
                    t["resolution"] = response
                    t["resolved_at"] = datetime.datetime.utcnow().isoformat() + "Z"
                    self.state["hitl_resolved"].append(t)

    def _present_trigger(self, trigger: dict):
        print(f"  [{trigger.get('trigger_id', 'HITL-?')}] {trigger.get('trigger_type', '')}")
        print(f"  Source: {trigger.get('source', 'agent')}")
        print(f"\n  {trigger.get('message', trigger.get('detail', ''))}\n")
        options = trigger.get("options", [])
        for opt in options:
            print(f"    {opt}")
        print()

    # ------------------------------------------------------------------
    # Quality checks
    # ------------------------------------------------------------------
    def _quality_check(self, a2_handoff, scorecard_path, writeup_path) -> list:
        checks = []

        # QC-001: Scorecard exists
        sc_exists = scorecard_path and os.path.exists(scorecard_path)
        checks.append({"id": "QC-001", "name": "Scorecard file exists", "severity": "CRITICAL",
                        "result": sc_exists, "detail": "" if sc_exists else "Scorecard not found"})

        # QC-002: Scorecard opens
        if sc_exists:
            try:
                import openpyxl
                openpyxl.load_workbook(scorecard_path)
                checks.append({"id": "QC-002", "name": "Scorecard opens cleanly", "severity": "CRITICAL", "result": True, "detail": ""})
            except Exception as e:
                checks.append({"id": "QC-002", "name": "Scorecard opens cleanly", "severity": "CRITICAL", "result": False, "detail": str(e)})

        # QC-003: Metrics coverage (spot check)
        expected = set(a2_handoff.get("metrics", {}).keys())
        checks.append({"id": "QC-003", "name": "Metrics present in handoff", "severity": "WARNING",
                        "result": len(expected) >= 15,
                        "detail": f"Only {len(expected)} metrics extracted" if len(expected) < 15 else ""})

        # QC-004: Writeup exists
        wp_exists = writeup_path and os.path.exists(writeup_path)
        checks.append({"id": "QC-004", "name": "IC write-up file exists", "severity": "CRITICAL",
                        "result": wp_exists, "detail": "" if wp_exists else "Write-up not found"})

        # QC-005: Write-up length
        if wp_exists:
            content = Path(writeup_path).read_text(encoding="utf-8")
            wc = len(content.split())
            checks.append({"id": "QC-005", "name": "Write-up meets minimum length", "severity": "WARNING",
                            "result": wc >= 800, "detail": f"Word count: {wc}"})

            # QC-006: Recommendation alignment
            verdict = a2_handoff.get("overall_assessment", {}).get("preliminary_verdict", "")
            has_rec = "RECOMMENDATION:" in content or "**RECOMMENDATION" in content
            checks.append({"id": "QC-006", "name": "Recommendation present in write-up", "severity": "WARNING",
                            "result": has_rec, "detail": "" if has_rec else "No RECOMMENDATION: found in memo"})

            # QC-008: Research gaps appendix
            has_gaps = "Research Gap" in content or "Outstanding Research" in content
            checks.append({"id": "QC-008", "name": "Research gaps present", "severity": "WARNING",
                            "result": has_gaps, "detail": "" if has_gaps else "No research gaps section found"})

            # QC-009: Assumptions flagged
            assumption_count = content.count("(Assumption")
            checks.append({"id": "QC-009", "name": "Assumptions flagged", "severity": "WARNING",
                            "result": assumption_count > 0, "detail": f"{assumption_count} assumptions found"})

        # QC-007: Unresolved BLOCKING HITL
        unresolved_blocking = [t for t in self.state.get("hitl_queue", [])
                                if not t.get("resolved")]
        checks.append({"id": "QC-007", "name": "No unresolved BLOCKING HITL triggers", "severity": "CRITICAL",
                        "result": len(unresolved_blocking) == 0,
                        "detail": f"Unresolved: {len(unresolved_blocking)}" if unresolved_blocking else ""})

        # Store in state
        self.state["quality_checks"] = checks
        self.state["completed_steps"].append("QC")

        critical_fails = [c for c in checks if not c["result"] and c["severity"] == "CRITICAL"]
        warnings = [c for c in checks if not c["result"] and c["severity"] == "WARNING"]

        if critical_fails:
            self._orch_log("QC_FAILED", f"Critical QC failures: {[c['id'] for c in critical_fails]}", "CRITICAL")
        elif warnings:
            self._orch_log("QC_WARNING", f"QC warnings: {[c['id'] for c in warnings]}", "WARNING")
        else:
            self._orch_log("QC_PASSED", "All quality checks passed")

        return checks

    # ------------------------------------------------------------------
    # Research gap report
    # ------------------------------------------------------------------
    def _compile_gap_report(self, a2_handoff) -> dict:
        metrics = a2_handoff.get("metrics", {})
        assessment = a2_handoff.get("overall_assessment", {})
        gaps = a2_handoff.get("research_gaps", [])

        strict = assessment.get("strict_count", 0)
        moderate = assessment.get("moderate_count", 0)
        fail = assessment.get("fail_count", 0)
        black = assessment.get("black_count", 0)
        scored = assessment.get("scored_count", strict + moderate + fail)
        total = assessment.get("total_criteria", scored + black) or 1
        coverage = round(assessment.get("confidence_pct", (scored / total * 100) if total else 0))

        confidence = "HIGH" if coverage >= 70 else "MEDIUM" if coverage >= 50 else "LOW"

        ranked = sorted(gaps, key=lambda g: (
            0 if (g.get("field") or g.get("field_id")) in self.CRITICAL_FIELDS and g.get("priority") == "HIGH" else
            1 if g.get("priority") == "HIGH" else
            2 if g.get("priority") == "MEDIUM" else 3
        ))

        return {
            "coverage_summary": {
                "total_metrics": total, "scored_metrics": scored,
                "black_metrics": black, "data_coverage_pct": coverage,
                "confidence_level": confidence,
            },
            "ranked_gaps": ranked,
        }

    # ------------------------------------------------------------------
    # Final notification
    # ------------------------------------------------------------------
    def _finalize(self, qc_results, gap_report):
        self.state["status"] = "completed"
        self.state["pipeline_end"] = datetime.datetime.utcnow().isoformat() + "Z"
        self.state["completed_steps"].append("DELIVERY")
        self._orch_log("PIPELINE_COMPLETED", "All steps done")

        self._save_master_log()
        self._print_completion_notification(qc_results, gap_report)

    def _print_completion_notification(self, qc_results, gap_report):
        outputs = self.state["outputs"]
        company = self.state.get("company_name", "Unknown")
        deal_id = self.state["deal_id"]
        deal_type = self.state.get("deal_type_confirmed", "unknown")
        coverage = gap_report["coverage_summary"]
        ranked_gaps = gap_report["ranked_gaps"]

        # Read recommendation from write-up if possible
        recommendation = "See write-up"
        if outputs.get("writeup_path") and os.path.exists(outputs["writeup_path"]):
            content = Path(outputs["writeup_path"]).read_text(encoding="utf-8")
            m = re.search(r'\*\*RECOMMENDATION:\s*(.+?)\*\*', content)
            if m:
                recommendation = m.group(1).strip()

        critical_fails = [c for c in qc_results if not c["result"] and c["severity"] == "CRITICAL"]
        warnings = [c for c in qc_results if not c["result"] and c["severity"] == "WARNING"]

        qc_status = "✅ All quality checks passed." if not critical_fails and not warnings \
            else (f"❌ {len(critical_fails)} critical QC failure(s)" if critical_fails
                  else f"⚠️  {len(warnings)} quality check warning(s)")

        top_gaps = ranked_gaps[:3]
        gap_lines = "\n".join(
            f"  {i+1}. [{g.get('priority','?')}] {g.get('field') or g.get('field_id','')} — {(g.get('gap_description') or g.get('description',''))[:60]}"
            for i, g in enumerate(top_gaps)
        ) or "  None identified"

        print("\n" + "═" * 62)
        print(f"  DEAL PIPELINE COMPLETE — {company}")
        print(f"  Deal ID: {deal_id} | Type: {deal_type}")
        print(f"  Completed: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}")
        print("═" * 62)
        print(f"\nRECOMMENDATION\n  ┌{'─'*50}┐")
        print(f"  │  {recommendation[:48]:<48}  │")
        print(f"  └{'─'*50}┘")
        print(f"\nSCORECARD SUMMARY")
        # Try to pull from handoff
        a2_path = outputs.get("agent2_handoff_path")
        if a2_path and os.path.exists(a2_path):
            with open(a2_path) as f:
                a2 = json.load(f)
            oa = a2.get("overall_assessment", {})
            print(f"  ✅ STRICT:   {oa.get('strict_count',0):>3}  criteria met at target threshold")
            print(f"  🟡 MODERATE: {oa.get('moderate_count',0):>3}  criteria at acceptable level")
            print(f"  🔴 FAIL:     {oa.get('fail_count',0):>3}  criteria below threshold")
            print(f"  ⬛ MISSING:  {oa.get('black_count',0):>3}  criteria could not be assessed")
            if oa.get("critical_fails"):
                print(f"\n  ⚠️  Critical fails: {', '.join(oa['critical_fails'])}")
        print(f"\nRESEARCH GAPS")
        print(f"  Data coverage: {coverage['data_coverage_pct']}% of criteria scored")
        print(f"  Confidence in recommendation: {coverage['confidence_level']}")
        print(f"\n  Top gaps:\n{gap_lines}")
        print(f"\nOUTPUT FILES")
        print(f"  📊 Scorecard:  {outputs.get('scorecard_path','Not generated')}")
        print(f"  📄 IC Memo:    {outputs.get('writeup_path','Not generated')}")
        print(f"  📋 Master Log: {outputs.get('master_log_path','Not saved yet')}")
        print(f"\nQUALITY CHECKS")
        print(f"  {qc_status}")
        if critical_fails:
            for c in critical_fails:
                print(f"  ❌ {c['id']}: {c['name']} — {c['detail']}")
        if warnings:
            for w in warnings:
                print(f"  ⚠️  {w['id']}: {w['name']} — {w['detail']}")
        print("\n" + "═" * 62)
        print("  Next: Review IC memo → address research gaps → present to IC.")
        print("═" * 62 + "\n")

    def _notify_failure(self, error_detail: str):
        print("\n" + "═" * 62)
        print(f"  ⚠️  PIPELINE FAILED")
        print(f"  Deal ID: {self.state.get('deal_id','?')}")
        print(f"  Failed at step: {self.state.get('current_step','?')}")
        print(f"  Error: {error_detail}")
        print(f"  Completed steps: {self.state.get('completed_steps',[])}")
        print("═" * 62 + "\n")

    # ------------------------------------------------------------------
    # State & logging helpers
    # ------------------------------------------------------------------
    def _init_state(self, deal_id, run_id, file_paths):
        self.state = {
            "schema_version": "0.1",
            "deal_id": deal_id,
            "run_id": run_id,
            "pipeline_start": datetime.datetime.utcnow().isoformat() + "Z",
            "pipeline_end": None,
            "status": "running",
            "current_step": "INTAKE",
            "completed_steps": [],
            "source_files": [os.path.basename(f) for f in file_paths],
            "deal_type_confirmed": None,
            "company_name": None,
            "agents_executed": [],
            "outputs": {
                "agent1_handoff_path": None,
                "agent2_handoff_path": None,
                "scorecard_path": None,
                "writeup_path": None,
                "master_log_path": None,
            },
            "hitl_queue": [],
            "hitl_resolved": [],
            "agent_errors": [],
            "quality_checks": [],
        }

        # Create directories
        for d in ["intake", "extracted", "scorecards", "writeups", "logs", "tmp"]:
            (self.base_dir / d / deal_id).mkdir(parents=True, exist_ok=True)

    def _update_step(self, step: str):
        self.state["current_step"] = step

    def _assign_deal_id(self) -> str:
        date_str = datetime.date.today().strftime("%Y%m%d")
        extracted_dir = self.base_dir / "extracted"
        existing = [d.name for d in extracted_dir.iterdir() if d.is_dir() and d.name.startswith(f"DL-{date_str}")] \
            if extracted_dir.exists() else []
        counter = len(existing) + 1
        return f"DL-{date_str}-{counter:04d}"

    def _save_state(self):
        deal_id = self.state["deal_id"]
        state_path = self.base_dir / "tmp" / deal_id / "pipeline_state.json"
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(self.state, indent=2))

    def _save_master_log(self):
        deal_id = self.state["deal_id"]
        date_str = datetime.date.today().strftime("%Y-%m-%d")
        log_path = self.base_dir / "logs" / f"deal_{deal_id}_pipeline_log_{date_str}.json"

        log_doc = {
            "deal_id": deal_id,
            "run_id": self.state["run_id"],
            "pipeline_start": self.state["pipeline_start"],
            "pipeline_end": self.state.get("pipeline_end"),
            "status": self.state.get("status"),
            "agents_executed": self.state.get("agents_executed", []),
            "final_outputs": self.state.get("outputs", {}),
            "quality_checks": self.state.get("quality_checks", []),
            "log": sorted(self.master_log, key=lambda e: e.get("timestamp", "")),
        }
        log_path.write_text(json.dumps(log_doc, indent=2))
        self.state["outputs"]["master_log_path"] = str(log_path)

    def _orch_log(self, action: str, detail: str, severity: str = "INFO"):
        entry = {
            "timestamp": datetime.datetime.utcnow().isoformat() + "Z",
            "agent": "orchestrator",
            "action": action,
            "detail": detail,
            "severity": severity,
            "human_input_required": False,
            "human_input_received": None,
        }
        self.master_log.append(entry)

    def _update_master_memo_path(self, a2_handoff: dict, writeup_path: str):
        """Back-fill the IC Memo path into the last row of the master tracker."""
        try:
            import openpyxl as _xl
            year = datetime.date.today().year
            master_path = self.base_dir / "scorecards" / f"master_deal_tracker_{year}.xlsx"
            if not master_path.exists():
                return
            wb = _xl.load_workbook(str(master_path))
            ws = wb.active
            last_row = ws.max_row
            # IC Memo is the last column (find it by header in row 2)
            memo_col = None
            for col in range(1, ws.max_column + 1):
                if ws.cell(row=2, column=col).value == 'IC Memo':
                    memo_col = col
                    break
            if memo_col and last_row > 2:
                ws.cell(row=last_row, column=memo_col).value = writeup_path
            wb.save(str(master_path))
        except Exception as e:
            self._orch_log("MASTER_MEMO_UPDATE_FAILED", str(e), "WARNING")

    def _load_config(self, override: dict) -> dict:
        defaults = {
            "hitl_delivery": "inline",
            "on_likely_fail": "complete_pipeline",
            "batch_mode": "sequential",
            "log_verbosity": "full",
            "notify_on_completion": True,
            "quality_check_strict": True,
        }
        config_path = self.base_dir / "config" / "orchestrator_config.json"
        if config_path.exists():
            with open(config_path) as f:
                file_config = json.load(f)
            defaults.update(file_config)
        if override:
            defaults.update(override)
        return defaults
