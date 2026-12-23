"""Pure diagnostic formatting: no HTTP, credentials or provider traffic."""
from src.sofort_orchestrator.application.temuflow_record_only import _diagnostic


def test_known_stage_captures_actual_http_status(caplog):
    _diagnostic("evidence_http", 500)
    _diagnostic("evidence_exchange", 500)
    assert [record.getMessage() for record in caplog.records] == [
        "TEMUFLOW_RECORD_ONLY_DIAGNOSTIC stage=evidence_http status=500",
        "TEMUFLOW_RECORD_ONLY_DIAGNOSTIC stage=evidence_exchange status=500",
    ]


def test_untrusted_stage_and_status_do_not_leak(caplog):
    _diagnostic("untrusted-upstream-text", 200)
    _diagnostic("evidence_exchange", "untrusted-upstream-value")
    _diagnostic("evidence_exchange", 999)
    _diagnostic("evidence_exchange", True)
    assert [record.getMessage() for record in caplog.records] == [
        "TEMUFLOW_RECORD_ONLY_DIAGNOSTIC stage=evidence_exchange status=None",
    ] * 3
