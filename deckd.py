#!/usr/bin/env python3
"""
Always-on Stream Deck daemon for local usage display and prompt insertion.
"""

from __future__ import annotations

import argparse
import json
import logging
import shlex
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from server import StreamDeckError, StreamDeckState

CONFIG_DIR = Path.home() / ".streamdeck-mcp"
DECKD_CONFIG_FILE = CONFIG_DIR / "deckd.json"
PROMPTS_DIR = CONFIG_DIR / "prompts"
LOG_FILE = CONFIG_DIR / "deckd.log"
HELPER_PATH = Path(__file__).resolve().parent / "helpers" / "deck-type"
USAGE_COMMAND = ["/Users/raza/Projects/meter/cli/usage-hud", "--json"]
POLL_SECONDS = 60

GREEN = (22, 120, 60)
AMBER = (176, 117, 0)
RED = (168, 46, 46)
GRAY = (72, 72, 72)
BLACK = (0, 0, 0)
WHITE = (255, 255, 255)


@dataclass
class ButtonConfig:
    key: int
    type: str
    label: str | None = None
    provider: str | None = None
    windows: list[str] = field(default_factory=list)
    file: str | None = None
    command: list[str] | str | None = None
    allow_newlines: bool = False


@dataclass
class DeckdConfig:
    poll_seconds: int = POLL_SECONDS
    helper_path: Path = HELPER_PATH
    usage_command: list[str] = field(default_factory=lambda: list(USAGE_COMMAND))
    buttons: list[ButtonConfig] = field(default_factory=list)


@dataclass
class UsageWindow:
    name: str
    left_percent: float | None
    error: str | None = None
    missing: bool = False


@dataclass
class UsageButtonState:
    text: str
    bg_color: tuple[int, int, int]
    gray: bool
    min_left_percent: float | None


@dataclass
class CommandInvocation:
    argv: list[str]
    input_text: str | None = None


def setup_logging(foreground: bool = False) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [logging.FileHandler(LOG_FILE)]
    if foreground:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
    )


def default_config() -> DeckdConfig:
    return DeckdConfig(
        buttons=[
            ButtonConfig(
                key=0,
                type="usage",
                label="Codex",
                provider="codex",
                windows=["5h", "Week"],
            ),
            ButtonConfig(key=1, type="usage", label="Claude", provider="claude", windows=["5h"]),
            ButtonConfig(key=5, type="prompt", label="Prompt 1", file="prompt-1.txt"),
            ButtonConfig(key=6, type="prompt", label="Prompt 2", file="prompt-2.txt"),
        ]
    )


def write_default_files() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    PROMPTS_DIR.mkdir(parents=True, exist_ok=True)
    if not DECKD_CONFIG_FILE.exists():
        cfg = default_config()
        DECKD_CONFIG_FILE.write_text(
            json.dumps(
                {
                    "poll_seconds": cfg.poll_seconds,
                    "helper_path": str(cfg.helper_path),
                    "usage_command": cfg.usage_command,
                    "buttons": [button.__dict__ for button in cfg.buttons],
                },
                indent=2,
            )
            + "\n"
        )
    for name in ("prompt-1.txt", "prompt-2.txt"):
        prompt = PROMPTS_DIR / name
        if not prompt.exists():
            prompt.write_text("")


def load_config(path: Path = DECKD_CONFIG_FILE) -> DeckdConfig:
    if not path.exists():
        write_default_files()
    raw = json.loads(path.read_text())
    buttons = [ButtonConfig(**item) for item in raw.get("buttons", [])]
    return DeckdConfig(
        poll_seconds=int(raw.get("poll_seconds", POLL_SECONDS)),
        helper_path=Path(raw.get("helper_path", HELPER_PATH)).expanduser(),
        usage_command=list(raw.get("usage_command", USAGE_COMMAND)),
        buttons=buttons,
    )


def normalize_prompt(text: str, allow_newlines: bool = False) -> str:
    if allow_newlines:
        return text
    return " ".join(text.split())


def prompt_invocation(button: ButtonConfig, config: DeckdConfig) -> CommandInvocation:
    if not button.file:
        raise ValueError("Prompt button is missing file")
    prompt_path = Path(button.file).expanduser()
    if not prompt_path.is_absolute():
        prompt_path = PROMPTS_DIR / prompt_path
    text = normalize_prompt(prompt_path.read_text(), button.allow_newlines)
    return CommandInvocation([str(config.helper_path)], input_text=text)


def command_invocation(button: ButtonConfig) -> CommandInvocation:
    if isinstance(button.command, list):
        return CommandInvocation([str(part) for part in button.command])
    if isinstance(button.command, str):
        return CommandInvocation(shlex.split(button.command))
    raise ValueError("Command button is missing command")


def command_argv(button: ButtonConfig) -> list[str]:
    return command_invocation(button).argv


def run_invocation(invocation: CommandInvocation) -> None:
    try:
        completed = subprocess.run(
            invocation.argv,
            input=invocation.input_text,
            text=True,
            capture_output=True,
            check=False,
        )
    except Exception:
        logging.exception("button command failed to start: %s", invocation.argv)
        return
    if completed.returncode != 0:
        stderr = completed.stderr.strip()
        detail = f": {stderr}" if stderr else ""
        logging.error(
            "button command exited %s: %s%s",
            completed.returncode,
            invocation.argv,
            detail,
        )


def start_invocation(invocation: CommandInvocation) -> None:
    thread = threading.Thread(target=run_invocation, args=(invocation,), daemon=True)
    thread.start()


def run_usage_command(command: list[str]) -> dict[str, Any] | None:
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
    except Exception:
        logging.exception("usage command failed to run")
        return None
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError:
        logging.error("usage command returned no valid JSON")
        return None


def _get_case_insensitive(data: dict[str, Any], key: str) -> Any:
    if key in data:
        return data[key]
    lowered = key.lower()
    for candidate, value in data.items():
        if str(candidate).lower() == lowered:
            return value
    return None


def _find_provider(data: dict[str, Any], provider: str) -> Any:
    direct = _get_case_insensitive(data, provider)
    if direct is not None:
        return direct
    providers = data.get("providers")
    if isinstance(providers, list):
        for item in providers:
            if not isinstance(item, dict):
                continue
            item_provider = str(item.get("provider", "")).lower()
            item_name = str(item.get("displayName", "")).lower()
            if provider.lower() in (item_provider, item_name):
                return item
    return None


def _find_window(windows_data: Any, name: str) -> Any:
    if isinstance(windows_data, dict):
        return _get_case_insensitive(windows_data, name)
    if isinstance(windows_data, list):
        for item in windows_data:
            if not isinstance(item, dict):
                continue
            label = str(item.get("label", "")).lower()
            window_name = str(item.get("name", "")).lower()
            if name.lower() in (label, window_name):
                return item
    return None


def _percent_from(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    if not isinstance(value, dict):
        return None
    for key in ("leftPercent", "left_percent", "remainingPercent", "remaining_percent"):
        found = value.get(key)
        if isinstance(found, (int, float)):
            return float(found)
    return None


def parse_usage_windows(
    data: dict[str, Any],
    provider: str,
    expected: list[str],
) -> list[UsageWindow]:
    provider_data = _find_provider(data, provider)
    windows_data: Any = provider_data
    provider_error = None
    if isinstance(provider_data, dict):
        provider_error = provider_data.get("error")
        windows_data = provider_data.get("windows", provider_data)

    windows: list[UsageWindow] = []
    for name in expected:
        raw_window = _find_window(windows_data, name)
        left_percent = _percent_from(raw_window)
        error = provider_error
        if isinstance(raw_window, dict) and raw_window.get("error"):
            error = str(raw_window["error"])
        windows.append(
            UsageWindow(
                name=name,
                left_percent=left_percent,
                error=str(error) if error else None,
                missing=raw_window is None or left_percent is None,
            )
        )
    return windows


def color_for_percent(left_percent: float | None, gray: bool = False) -> tuple[int, int, int]:
    if gray or left_percent is None:
        return GRAY
    if left_percent > 60:
        return GREEN
    if left_percent >= 25:
        return AMBER
    return RED


def usage_button_state(data: dict[str, Any], button: ButtonConfig) -> UsageButtonState:
    if not button.provider:
        raise ValueError("Usage button is missing provider")
    windows = parse_usage_windows(data, button.provider, button.windows)
    gray = any(window.error or window.missing for window in windows)
    percents = [window.left_percent for window in windows if window.left_percent is not None]
    min_left = min(percents) if percents else None
    label = button.label or button.provider.title()
    parts = [label]
    for window in windows:
        value = "--" if window.left_percent is None else f"{round(window.left_percent):.0f}%"
        parts.append(f"{window.name} {value}")
    return UsageButtonState(
        text="\n".join(parts),
        bg_color=color_for_percent(min_left, gray),
        gray=gray,
        min_left_percent=min_left,
    )


class DeckDaemon:
    def __init__(self, config: DeckdConfig, state: StreamDeckState | None = None) -> None:
        self.config = config
        self.state = state or StreamDeckState()
        self.last_usage: dict[str, Any] | None = None
        self.running = True
        self._button_map = {button.key: button for button in config.buttons}

    def connect(self) -> None:
        info = self.state.connect()
        logging.info("connected deck: %s", info)
        self.render_static_buttons()
        self.refresh_usage()

    def render_static_buttons(self) -> None:
        for button in self.config.buttons:
            if button.type == "prompt":
                self.state.set_button_image(
                    button.key,
                    text=button.label or "Prompt",
                    bg_color=(36, 74, 120),
                    text_color=WHITE,
                    font_size=13,
                    save_state=False,
                )
            elif button.type == "command":
                self.state.set_button_image(
                    button.key,
                    text=button.label or "Command",
                    bg_color=BLACK,
                    text_color=WHITE,
                    font_size=13,
                    save_state=False,
                )

    def refresh_usage(self) -> None:
        data = run_usage_command(self.config.usage_command)
        if data is not None:
            self.last_usage = data
        if self.last_usage is None:
            return
        for button in self.config.buttons:
            if button.type != "usage":
                continue
            rendered = usage_button_state(self.last_usage, button)
            self.state.set_button_image(
                button.key,
                text=rendered.text,
                bg_color=rendered.bg_color,
                text_color=WHITE,
                font_size=12,
                save_state=False,
            )

    def handle_button(self, key: int) -> None:
        button = self._button_map.get(key)
        if not button:
            return
        if button.type == "prompt":
            invocation = prompt_invocation(button, self.config)
        elif button.type == "command":
            invocation = command_invocation(button)
        else:
            return
        if not invocation.argv:
            return
        start_invocation(invocation)

    def install_callback(self) -> None:
        def callback(deck: Any, key: int, state: bool) -> None:
            if state:
                try:
                    self.handle_button(key)
                except Exception:
                    logging.exception("button %s failed", key)

        if self.state.deck:
            self.state.deck.set_key_callback(callback)

    def ensure_connected(self) -> None:
        if self.state.deck:
            try:
                self.state.deck.key_count()
                if hasattr(self.state.deck, "get_serial_number"):
                    self.state.deck.get_serial_number()
                return
            except Exception:
                logging.warning("deck health check failed; reconnecting")
                self.state.disconnect()
        self.connect()
        self.install_callback()

    def run_forever(self) -> None:
        next_refresh = 0.0
        while self.running:
            try:
                self.ensure_connected()
                now = time.monotonic()
                if now >= next_refresh:
                    self.refresh_usage()
                    next_refresh = now + self.config.poll_seconds
                time.sleep(1)
            except StreamDeckError:
                logging.exception("deck unavailable")
                self.state.disconnect()
                time.sleep(5)
            except Exception:
                logging.exception("daemon loop failed")
                self.state.disconnect()
                time.sleep(5)

    def stop(self, *_args: Any) -> None:
        self.running = False
        self.state.disconnect()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--foreground", action="store_true")
    parser.add_argument("--write-default-config", action="store_true")
    args = parser.parse_args()

    setup_logging(args.foreground)
    if args.write_default_config:
        write_default_files()
        return

    config = load_config()
    daemon = DeckDaemon(config)
    signal.signal(signal.SIGTERM, daemon.stop)
    signal.signal(signal.SIGINT, daemon.stop)
    daemon.run_forever()


if __name__ == "__main__":
    main()
