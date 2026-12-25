from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.keyboards.main_menu import (
    BOT_COMMANDS_SPEC,
    BOT_DESCRIPTION,
    BOT_SHORT_DESCRIPTION,
)
from scripts.configure_telegram import (
    apply_bot_profile,
    is_valid_token_format,
    upsert_env_var,
)


def test_token_format_validation() -> None:
    assert is_valid_token_format("123456789:TEST_valid_token_string_123456") is True
    assert is_valid_token_format("not-a-token") is False
    assert is_valid_token_format("") is False


def test_upsert_env_var_preserves_other_settings(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# Comment\nTELEGRAM_BOT_TOKEN=\nLLM_API_KEY=keep_me\nLLM_MODEL=gpt-4o-mini\n",
        encoding="utf-8",
    )
    upsert_env_var(env_file, "TELEGRAM_BOT_TOKEN", "999999999:TEST_token_abcdefghij12345")
    content = env_file.read_text(encoding="utf-8")
    assert "TELEGRAM_BOT_TOKEN=999999999:TEST_token_abcdefghij12345" in content
    assert "LLM_API_KEY=keep_me" in content
    assert "LLM_MODEL=gpt-4o-mini" in content
    assert "# Comment" in content


@pytest.mark.asyncio
async def test_apply_bot_profile_calls_telegram_api_methods() -> None:
    fake_bot = SimpleNamespace(
        get_me=AsyncMock(return_value=SimpleNamespace(username="dota2_test_bot", first_name="Dota Helper")),
        set_my_commands=AsyncMock(return_value=True),
        set_my_short_description=AsyncMock(return_value=True),
        set_my_description=AsyncMock(return_value=True),
    )

    username, first_name = await apply_bot_profile(fake_bot)  # type: ignore[arg-type]

    assert username == "dota2_test_bot"
    assert first_name == "Dota Helper"
    fake_bot.set_my_commands.assert_awaited_once()
    sent_commands = fake_bot.set_my_commands.await_args.args[0]
    assert len(sent_commands) == len(BOT_COMMANDS_SPEC)
    assert [c.command for c in sent_commands] == [cmd for cmd, _ in BOT_COMMANDS_SPEC]

    fake_bot.set_my_short_description.assert_awaited_once_with(
        short_description=BOT_SHORT_DESCRIPTION
    )
    fake_bot.set_my_description.assert_awaited_once_with(description=BOT_DESCRIPTION)
