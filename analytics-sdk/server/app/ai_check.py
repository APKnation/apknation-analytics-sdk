"""Tries the configured AI with made-up sample data:  python -m app.ai_check ["your question"]"""
import os
import sys

from fastapi import HTTPException

from . import insights

SAMPLE = {
    "totals": {"revenue": 182400, "profit": 34200, "orders": 90},
    "bestSellers": [{"name": "Rice", "quantity": 228, "revenue": 182400, "profit": 34200}],
    "unsold": ["Soap"],
    "findings": [{"code": "up", "args": [11]}],
}


def main() -> None:
    if not insights.ai_enabled():
        sys.exit("AI is not configured: set AI_MODEL, OLLAMA_MODEL or ANTHROPIC_API_KEY in .env")
    model = os.environ.get("AI_MODEL") or os.environ.get("OLLAMA_MODEL") or "Anthropic"
    questions = [None, *sys.argv[1:]] if sys.argv[1:] else [None, "Ni bidhaa gani haiuzwi, na nifanye nini?"]
    for question in questions:
        print(f"\n[{model}] {question or 'Uchambuzi wa moja kwa moja'}")
        try:
            print(insights.explain(0, SAMPLE, "sw", question))
        except HTTPException as error:
            sys.exit(f"FAILED: {error.detail}")


if __name__ == "__main__":
    main()
