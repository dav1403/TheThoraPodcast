"""
llm_util.py
-----------
Shared helpers for reading Anthropic Messages API responses.

With extended/adaptive thinking enabled (the default on recent models),
`message.content[0]` can be a ThinkingBlock that has no `.text`, so a blind
`content[0].text` crashes on the first such response. Always go through
`first_text()`.
"""


import atexit
import logging
import os
import sys
import uuid

# One conversation = one pipeline run: every Claude call of this process shares
# this $ai_session_id in PostHog AI Observability.
AI_SESSION_ID = f"pipeline-run-{uuid.uuid4()}"

_posthog: dict = {}  # holds the shared Posthog client once built


def anthropic_client(anthropic_module, api_key):
    """Anthropic client for the pipeline scripts.

    Returns PostHog's drop-in wrapper (same constructor args, same call API) so
    every messages.create() lands in AI Observability as an $ai_generation. When
    PostHog is not configured (POSTHOG_API_KEY unset) or the `posthog` package is
    missing, returns the plain client so the pipeline runs unchanged.
    """
    ph_key = os.environ.get("POSTHOG_API_KEY")
    if not ph_key:
        print("WARNING: POSTHOG_API_KEY variable required by PostHog is missing or un-configured, "
              "this causes events to be silently missed. This error stops appearing once "
              "POSTHOG_API_KEY is configured", file=sys.stderr)
        return anthropic_module.Anthropic(api_key=api_key)
    try:
        from posthog import Posthog
        from posthog.ai.anthropic import Anthropic as PostHogAnthropic
    except ImportError:
        print("WARNING: posthog package not installed - Claude calls are not traced",
              file=sys.stderr)
        return anthropic_module.Anthropic(api_key=api_key)
    if "client" not in _posthog:  # callers may build several Anthropic clients: share one
        _posthog["client"] = Posthog(
            ph_key,
            host=os.environ.get("POSTHOG_HOST"),
            privacy_mode=False,  # capture prompt/completion content; True excludes it
        )
        atexit.register(_posthog["client"].shutdown)  # short-lived script: flush on exit
    return PostHogAnthropic(api_key=api_key, posthog_client=_posthog["client"])


_LOGGER_NAME = "thethorapodcast.pipeline"
_log_state: dict = {}  # holds the dedicated PostHog-exported logger once built


def pipeline_logger() -> logging.Logger:
    """Dedicated logger whose records are exported to PostHog Logs over OTLP.

    Only lines emitted through THIS logger leave the machine: it is not attached
    to the root logger and does not propagate, so the scripts' existing
    print()/logging output is untouched. To also export the app's existing
    loggers, attach the same handler to the root logger, e.g.
    `logging.getLogger().addHandler(<this logger>.handlers[0])`.

    Without POSTHOG_API_KEY (or the OpenTelemetry packages) it returns a logger
    with no handlers, so callers never need to guard and the pipeline never
    breaks. Delivery is batched in the background and flushed once at exit.
    """
    if "logger" in _log_state:
        return _log_state["logger"]
    logger = logging.getLogger(_LOGGER_NAME)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    _log_state["logger"] = logger
    ph_key = os.environ.get("POSTHOG_API_KEY")
    if not ph_key:
        print("WARNING: POSTHOG_API_KEY variable required by PostHog is missing or un-configured, "
              "this causes events to be silently missed. This error stops appearing once "
              "POSTHOG_API_KEY is configured", file=sys.stderr)
        logger.addHandler(logging.NullHandler())
        return logger
    host = (os.environ.get("POSTHOG_HOST") or "").rstrip("/")
    if not host:  # never guess a region: the wrong one would send logs to the wrong project
        print("WARNING: POSTHOG_HOST variable required by PostHog is missing or un-configured, "
              "this causes events to be silently missed. This error stops appearing once "
              "POSTHOG_HOST is configured", file=sys.stderr)
        logger.addHandler(logging.NullHandler())
        return logger
    try:
        from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
        from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
        from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
        from opentelemetry.sdk.resources import Resource

        provider = LoggerProvider(resource=Resource.create({"service.name": "thethorapodcast-pipeline"}))
        provider.add_log_record_processor(BatchLogRecordProcessor(OTLPLogExporter(
            endpoint=f"{host}/i/v1/logs",
            headers={"Authorization": f"Bearer {ph_key}"},
        )))
        logger.addHandler(LoggingHandler(level=logging.INFO, logger_provider=provider))
        atexit.register(provider.shutdown)  # short-lived script: flush once at exit
    except Exception as exc:  # noqa: BLE001 - logging must never break the pipeline
        print(f"WARNING: PostHog log export disabled ({type(exc).__name__}: {exc})", file=sys.stderr)
        logger.addHandler(logging.NullHandler())
    return logger


def ph_kwargs(client, trace_id=None) -> dict:
    """Per-call PostHog kwargs for messages.create(), or {} for a plain client
    (the vanilla Anthropic SDK rejects unknown kwargs). The pipeline has no user
    identity, so events stay anonymous (no posthog_distinct_id). Pass the same
    `trace_id` to every call of one turn so they group into one trace."""
    if not type(client).__module__.startswith("posthog."):
        return {}
    kwargs = {"posthog_properties": {"$ai_session_id": AI_SESSION_ID}}
    if trace_id:
        kwargs["posthog_trace_id"] = trace_id
    return kwargs


def first_text(message) -> str:
    """Text of the first `text` content block, stripped; "" if there is none."""
    for block in getattr(message, "content", None) or []:
        if getattr(block, "type", None) == "text":
            return (getattr(block, "text", "") or "").strip()
    return ""
