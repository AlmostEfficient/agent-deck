import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

mock_streamdeck = MagicMock()
mock_streamdeck.DeviceManager = MagicMock
mock_streamdeck.ImageHelpers = MagicMock()
mock_streamdeck.ImageHelpers.PILHelper = MagicMock()
sys.modules["StreamDeck"] = mock_streamdeck
sys.modules["StreamDeck.DeviceManager"] = mock_streamdeck
sys.modules["StreamDeck.ImageHelpers"] = mock_streamdeck.ImageHelpers

from deckd import (  # noqa: E402
    AMBER,
    GRAY,
    GREEN,
    RED,
    ButtonConfig,
    CommandInvocation,
    DeckDaemon,
    DeckdConfig,
    command_argv,
    load_config,
    normalize_prompt,
    prompt_invocation,
    run_invocation,
    run_usage_command,
    usage_button_state,
)


def test_load_config(tmp_path: Path):
    config_file = tmp_path / "deckd.json"
    config_file.write_text(
        json.dumps(
            {
                "poll_seconds": 30,
                "helper_path": "/tmp/deck-type",
                "usage_command": ["/tmp/usage-hud", "--json"],
                "buttons": [
                    {"key": 0, "type": "usage", "provider": "codex", "windows": ["5h"]},
                    {"key": 2, "type": "prompt", "file": "x.txt"},
                ],
            }
        )
    )

    config = load_config(config_file)

    assert config.poll_seconds == 30
    assert config.helper_path == Path("/tmp/deck-type")
    assert config.usage_command == ["/tmp/usage-hud", "--json"]
    assert config.buttons[0].provider == "codex"


def test_prompt_newline_normalization():
    assert normalize_prompt("one\ntwo\r\n three\tfour") == "one two three four"
    assert normalize_prompt("one\ntwo", allow_newlines=True) == "one\ntwo"


def test_prompt_command_uses_helper_and_normalized_text(tmp_path: Path):
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("hello\nworld")
    config = DeckdConfig(helper_path=Path("/tmp/deck-type"))
    button = ButtonConfig(key=0, type="prompt", file=str(prompt))

    invocation = prompt_invocation(button, config)

    assert invocation.argv == ["/tmp/deck-type"]
    assert invocation.input_text == "hello world"


def test_command_argv_supports_list_and_string():
    list_button = ButtonConfig(key=0, type="command", command=["open", "-a", "TextEdit"])
    assert command_argv(list_button) == [
        "open",
        "-a",
        "TextEdit",
    ]
    assert command_argv(ButtonConfig(key=0, type="command", command="echo 'hello world'")) == [
        "echo",
        "hello world",
    ]


def test_usage_json_parsing_including_stale_true():
    data = {
        "stale": True,
        "codex": {
                "windows": {"5h": {"leftPercent": 80}, "week": {"leftPercent": 40}}
        },
    }
    button = ButtonConfig(
        key=0, type="usage", label="Codex", provider="codex", windows=["5h", "Week"]
    )

    rendered = usage_button_state(data, button)

    assert rendered.text == "Codex\n5h 80%\nWeek 40%"
    assert rendered.bg_color == AMBER
    assert rendered.gray is False
    assert rendered.min_left_percent == 40


def test_usage_json_parsing_real_usage_hud_shape():
    data = {
        "providers": [
            {
                "displayName": "Codex",
                "provider": "codex",
                "windows": [
                    {"label": "5h", "leftPercent": 93},
                    {"label": "Week", "leftPercent": 65},
                ],
            },
            {
                "displayName": "Claude",
                "provider": "claude",
                "windows": [{"label": "5h", "leftPercent": 72}],
            },
        ]
    }
    codex = ButtonConfig(
        key=0, type="usage", label="Codex", provider="codex", windows=["5h", "Week"]
    )
    claude = ButtonConfig(key=1, type="usage", label="Claude", provider="claude", windows=["5h"])

    assert usage_button_state(data, codex).text == "Codex\n5h 93%\nWeek 65%"
    assert usage_button_state(data, codex).bg_color == GREEN
    assert usage_button_state(data, claude).text == "Claude\n5h 72%"


@pytest.mark.parametrize(
    ("percent", "color"),
    [
        (61, GREEN),
        (60, AMBER),
        (25, AMBER),
        (24, RED),
    ],
)
def test_usage_color_thresholds(percent: int, color: tuple[int, int, int]):
    data = {"claude": {"windows": {"5h": {"leftPercent": percent}}}}
    button = ButtonConfig(key=1, type="usage", label="Claude", provider="claude", windows=["5h"])

    assert usage_button_state(data, button).bg_color == color


def test_usage_gray_for_provider_error_and_missing_window():
    provider_error = {"codex": {"error": "offline", "windows": {"5h": {"leftPercent": 80}}}}
    missing_week = {"codex": {"windows": {"5h": {"leftPercent": 80}}}}
    button = ButtonConfig(
        key=0, type="usage", label="Codex", provider="codex", windows=["5h", "Week"]
    )

    assert usage_button_state(provider_error, button).bg_color == GRAY
    assert usage_button_state(missing_week, button).bg_color == GRAY


def test_last_good_retention_on_cli_failure():
    config = DeckdConfig(
        buttons=[ButtonConfig(key=0, type="usage", provider="codex", windows=["5h"])]
    )
    state = MagicMock()
    daemon = DeckDaemon(config, state=state)
    daemon.last_usage = {"codex": {"windows": {"5h": {"leftPercent": 70}}}}

    with patch("deckd.run_usage_command", return_value=None):
        daemon.refresh_usage()

    state.set_button_image.assert_called_once()
    assert daemon.last_usage == {"codex": {"windows": {"5h": {"leftPercent": 70}}}}


def test_run_usage_command_returns_none_for_no_json():
    completed = MagicMock(stdout="", returncode=1)
    with patch("deckd.subprocess.run", return_value=completed):
        assert run_usage_command(["usage-hud", "--json"]) is None


def test_mock_hardware_connect_and_render():
    deck = MagicMock()
    state = MagicMock()
    state.deck = deck
    state.connect.return_value = {"connected": True}
    config = DeckdConfig(
        buttons=[
            ButtonConfig(key=0, type="usage", provider="codex", windows=["5h"]),
            ButtonConfig(key=2, type="prompt", label="Draft", file="/tmp/prompt.txt"),
        ]
    )
    daemon = DeckDaemon(config, state=state)

    usage = {"codex": {"windows": {"5h": {"leftPercent": 90}}}}
    with patch("deckd.run_usage_command", return_value=usage):
        daemon.connect()

    state.connect.assert_called_once()
    deck.set_key_callback.assert_not_called()
    assert state.set_button_image.call_count == 2


def test_button_press_invokes_configured_command():
    config = DeckdConfig(buttons=[ButtonConfig(key=3, type="command", command=["echo", "ok"])])
    daemon = DeckDaemon(config, state=MagicMock())

    with patch("deckd.start_invocation") as start:
        daemon.handle_button(3)

    invocation = start.call_args.args[0]
    assert invocation.argv == ["echo", "ok"]
    assert invocation.input_text is None


def test_run_invocation_logs_nonzero_exit(caplog):
    completed = MagicMock(returncode=1, stderr="missing Accessibility")
    with patch("deckd.subprocess.run", return_value=completed):
        run_invocation(CommandInvocation(["/tmp/deck-type"], input_text="hello"))

    assert "missing Accessibility" in caplog.text


def test_usage_refresh_updates_button_state():
    config = DeckdConfig(
        buttons=[ButtonConfig(key=0, type="usage", provider="codex", windows=["5h"])]
    )
    state = MagicMock()
    daemon = DeckDaemon(config, state=state)

    usage = {"codex": {"windows": {"5h": {"leftPercent": 10}}}}
    with patch("deckd.run_usage_command", return_value=usage):
        daemon.refresh_usage()

    state.set_button_image.assert_called_once()
    assert state.set_button_image.call_args.kwargs["bg_color"] == RED


def test_reconnect_after_simulated_disconnect():
    state = MagicMock()
    state.deck = None
    daemon = DeckDaemon(DeckdConfig(), state=state)

    with patch.object(daemon, "connect") as connect:
        daemon.ensure_connected()

    connect.assert_called_once()
