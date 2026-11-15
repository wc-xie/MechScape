"""Worker wire contracts fail closed on malformed messages."""

from __future__ import annotations

import pytest

from mechscape.plugins.protocol import PluginJobCommand, frame_json, parse_json_frame


def test_json_frame_round_trip():
    command = PluginJobCommand(
        job_id="run-1", plugin_id="org.example.plugin", plugin_version="1.0.0",
        capability_id="org.example.plugin.analysis", seed=42,
    )
    assert parse_json_frame(frame_json(command))["seed"] == 42


def test_wrong_capability_namespace_and_truncated_frames():
    with pytest.raises(ValueError):
        PluginJobCommand(
            job_id="run-1", plugin_id="org.example.plugin", plugin_version="1.0.0",
            capability_id="org.other.analysis",
        )
    with pytest.raises(ValueError):
        parse_json_frame(b"\x08\x00\x00\x00{}")
