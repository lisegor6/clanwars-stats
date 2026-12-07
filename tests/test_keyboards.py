from app.bot.keyboards import VIEW_LABELS, clan_picker, main_menu, view_navigation


def callback_values(markup):
    return [button.callback_data for row in markup.inline_keyboard for button in row]


def test_main_menu_has_all_read_only_sections():
    callbacks = callback_values(main_menu())
    assert {f"nav:{section}" for section in VIEW_LABELS}.issubset(callbacks)
    assert "nav:status" in callbacks


def test_clan_picker_uses_database_id_not_tag_and_has_home():
    callbacks = callback_values(clan_picker("war", [(42, "Alpha", "#ABC")]))
    assert callbacks == ["view:war:42", "nav:main"]
    assert all(len(value.encode()) <= 64 for value in callbacks)


def test_view_navigation_supports_back_and_home():
    assert callback_values(view_navigation("reports")) == ["nav:reports", "nav:main"]
