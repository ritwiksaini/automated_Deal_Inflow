#!/opt/homebrew/bin/python3
"""
Deal Intake Pipeline — CLI Entry Point

Usage:
  python run_pipeline.py <file1> [file2] [file3] ...
  python run_pipeline.py --test
  python run_pipeline.py --resume <deal_id>

Examples:
  python run_pipeline.py teaser.pdf financials.xlsx
  python run_pipeline.py --test
"""

import sys
import os
import json
from pathlib import Path

# Ensure project root is on the path
sys.path.insert(0, str(Path(__file__).parent))

from agents.orchestrator import Orchestrator

BASE_DIR = Path(__file__).parent
TEST_TEASER = BASE_DIR / "tests" / "sample_deal_teaser.md"


def main():
    args = sys.argv[1:]

    if not args:
        print(__doc__)
        sys.exit(1)

    if args[0] == "--test":
        print(f"\n🧪 Running test pipeline with: {TEST_TEASER.name}")
        if not TEST_TEASER.exists():
            print(f"❌ Test file not found: {TEST_TEASER}")
            sys.exit(1)
        file_paths = [str(TEST_TEASER)]

    elif args[0] == "--resume":
        if len(args) < 2:
            print("Usage: python run_pipeline.py --resume <deal_id>")
            sys.exit(1)
        deal_id = args[1]
        state_path = BASE_DIR / "tmp" / deal_id / "pipeline_state.json"
        if not state_path.exists():
            print(f"❌ No pipeline state found for deal_id: {deal_id}")
            sys.exit(1)
        with open(state_path) as f:
            state = json.load(f)
        print(f"⚠️  Resume not fully implemented in MVP. State loaded from {state_path}")
        print(f"   Completed steps: {state.get('completed_steps', [])}")
        print(f"   Current step:    {state.get('current_step', '?')}")
        print(f"   Status:          {state.get('status', '?')}")
        sys.exit(0)

    else:
        file_paths = args
        missing = [f for f in file_paths if not os.path.exists(f)]
        if missing:
            print(f"❌ Files not found: {missing}")
            sys.exit(1)

    print(f"\n{'='*60}")
    print("  DEAL INTAKE PIPELINE v0.1-MVP")
    print(f"  Files: {[Path(f).name for f in file_paths]}")
    print(f"{'='*60}\n")

    orchestrator = Orchestrator(str(BASE_DIR))
    state = orchestrator.run_pipeline(file_paths)

    exit_code = 0 if state.get("status") in ("completed", "partial") else 1
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
