"""UI invariants for the next authorised test run; no production API required."""

import pytest
from aiogram.methods import EditMessageText, SendMessage
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.bot.ui import InteractivePresentation, interactive_chat, readable_html, with_home


def test_home_is_unique_last_and_does_not_mutate_signed_actions():
    source = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Сохранить", callback_data="vpi:n:signed-value")],
            [InlineKeyboardButton(text="Старое меню", callback_data="nav:main")],
        ]
    )
    result = with_home(source)
    assert result.inline_keyboard[-1][0].callback_data == "nav:main"
    assert result.inline_keyboard[0][0].callback_data == "vpi:n:signed-value"
    assert source.inline_keyboard[-1][0].text == "Старое меню"
    assert sum(b.callback_data == "nav:main" for row in result.inline_keyboard for b in row) == 1


def test_untrusted_names_are_escaped_and_field_values_are_retained():
    text = readable_html("🏰 <script>& clan\nАтаки: 3/30\nНет данных")
    assert "&lt;script&gt;&amp; clan" in text
    assert "<b>Атаки:</b> 3/30" in text
    assert "Нет данных" in text


@pytest.mark.parametrize(
    "method",
    [SendMessage(chat_id=1, text="hello"), EditMessageText(chat_id=1, message_id=1, text="hello")],
)
async def test_policy_scoped_to_user_replies_and_not_outbox(method):
    captured = []

    async def transport(bot, outgoing):
        captured.append(outgoing)

    policy = InteractivePresentation()
    await policy(transport, None, method)
    assert captured[-1] is method
    token = interactive_chat.set(1)
    try:
        await policy(transport, None, method)
        assert captured[-1].reply_markup.inline_keyboard[-1][0].callback_data == "nav:main"
        assert captured[-1].parse_mode == "HTML"
        foreign = SendMessage(chat_id=2, text="automatic delivery")
        await policy(transport, None, foreign)
        assert captured[-1] is foreign
    finally:
        interactive_chat.reset(token)
