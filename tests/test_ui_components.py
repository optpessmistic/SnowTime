"""共享 UI 视觉模型与双语文案的纯函数回归测试。"""

from engine import Card, CardKind, FruitSpawned
from ui.components import _sorted_hand, board_svg, card_face
from ui.i18n import TEXTS, describe_event, t


def test_translation_catalogs_keep_identical_keys():
    assert set(TEXTS["zh"]) == set(TEXTS["en"])


def test_board_svg_is_accessible_and_escapes_player_labels():
    svg = board_svg(
        {1: 2, 4: 1},
        {0: 4},
        lang="en",
        player_labels={0: '<script>alert("x")</script>'},
    )

    assert 'role="img"' in svg
    assert "<title" in svg and "<desc" in svg
    assert "P1" in svg
    assert "<script>" not in svg
    assert "&lt;script&gt;" in svg


def test_card_visuals_and_sorting_are_stable():
    wipe = Card(kind=CardKind.WIPE)
    one = Card(kind=CardKind.NUMBER, value=1)
    seven = Card(kind=CardKind.NUMBER, value=7)

    assert _sorted_hand((wipe, seven, one)) == [one, seven, wipe]
    number_style, face = card_face(seven)
    assert "snow-card--number" in number_style
    assert face == "7"


def test_board_svg_keeps_every_player_when_five_share_a_level():
    svg = board_svg(
        {4: 2},
        {pid: 4 for pid in range(5)},
        player_labels={pid: f"Player {pid + 1}" for pid in range(5)},
    )

    assert svg.count('role="group"') == 5
    for pid in range(5):
        assert f"Player {pid + 1}" in svg


def test_every_branch_has_a_preview_target_and_crowded_fruit_stays_visible():
    svg = board_svg({7: 3, 2: 8}, {pid: 7 for pid in range(5)})
    for level in range(1, 8):
        assert svg.count(f'class="snow-level-{level}"') == 1
    assert svg.count('class="snow-berry"') == 4  # three berries + the ×8 counter
    assert "×8" in svg
    assert svg.count('class="snow-pawn"') == 5
    assert "7 层 3 个果实" in svg


def test_preview_and_no_new_fruit_are_localized():
    event = FruitSpawned(rolls=(), placed=())
    for lang in ("en", "zh"):
        assert "()" not in describe_event(event, lang)
        preview = t(lang, "preview_level", level=6, count=3)
        assert "6" in preview and "3" in preview
        assert t(lang, "confirm_play") != t(lang, "confirm_replace")
