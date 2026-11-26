"""Personal AI chat (PHASE G).

    understand.py  question → intents, period, projects (rules: deterministic and testable)
    retrieval.py   intents → numbered records [S#] from the user's own data, per project
    verify.py      checks an answer against its records (citations, dates)
Orchestration (LLM call, fallbacks) is in app/agents/chat_orchestrator.py.
"""
