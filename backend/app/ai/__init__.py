"""Model adapters (PHASE C). Code that needs a model asks the registry, not a library:

    from app.ai import registry
    result, stats = registry.llm().chat_json(system=..., user=..., schema=..., purpose="report")

Implementations wrap the existing services (llm_service, stt_service, diarization_service),
so their behaviour, logging, offline guards and test hooks stay exactly as they were.
"""
