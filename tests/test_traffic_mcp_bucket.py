"""Two-pole test for the 'mcp' path bucket in app/traffic.py (chain assaymark_reach R02).

Pole A (green_after): /mcp and sub-paths like /mcp/list are assigned the '/mcp' bucket so
  the reach ledger can count MCP-endpoint requests as their own channel.

Pole B (red_before): without 'mcp' in _BUCKETS the same paths fall into 'other' -- confirms
  the fix was necessary and that this test would have caught the gap.
"""
from __future__ import annotations


def test_mcp_path_assigned_mcp_bucket():
    from app.traffic import bucket

    assert bucket("/mcp") == "/mcp", (
        "/mcp must be bucketed as '/mcp'; got %r -- 'mcp' is missing from _BUCKETS"
        % bucket("/mcp")
    )


def test_mcp_subpath_assigned_mcp_bucket():
    from app.traffic import bucket

    assert bucket("/mcp/list") == "/mcp", (
        "/mcp/list must be bucketed as '/mcp' (first segment only); got %r"
        % bucket("/mcp/list")
    )


def test_mcp_bucket_present_in_buckets_set():
    from app.traffic import _BUCKETS

    assert "mcp" in _BUCKETS, (
        "'mcp' must appear in _BUCKETS; current set: %r" % _BUCKETS
    )


def test_other_unknown_path_still_other():
    """Negative control: an unlisted path must still fall through to 'other'."""
    from app.traffic import bucket

    assert bucket("/totally-unknown-path-xyz") == "other", (
        "unlisted paths must bucket as 'other'; got %r" % bucket("/totally-unknown-path-xyz")
    )


def test_without_mcp_bucket_falls_to_other():
    """Red-before pole: simulate the pre-fix state by temporarily removing 'mcp'
    from _BUCKETS and confirm /mcp returns 'other'."""
    import app.traffic as _t

    original = set(_t._BUCKETS)
    _t._BUCKETS.discard("mcp")
    try:
        result = _t.bucket("/mcp")
        assert result == "other", (
            "without 'mcp' in _BUCKETS, /mcp must bucket as 'other'; got %r" % result
        )
    finally:
        _t._BUCKETS.add("mcp")
        assert _t.bucket("/mcp") == "/mcp", "restore failed"
