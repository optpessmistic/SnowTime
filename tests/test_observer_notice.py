"""The replacement prompt must be useful without revealing private replacement cards."""

from unittest.mock import patch

import pytest

from engine import CommitCard, PeekReplace, apply_action
from server import project, project_spectator
from tests.helpers import PEEK, RECOVER, WIPE, commit_all, custom_state, num
from ui.widgets import _observer_cards, observer_notice


@pytest.mark.parametrize(
    ("lang", "warning", "card"),
    [("zh", "P2、P4 已亮出暴风雪", "暴风雪"), ("en", "Blizzard revealed by P2, P4", "Blizzard")],
)
def test_observer_sees_every_blizzard_next_to_their_cards(lang, warning, card):
    state, _ = commit_all(custom_state([{}, {}, {}, {}]), {0: PEEK, 1: WIPE, 2: num(3), 3: WIPE})
    with patch("ui.widgets.ui") as ui:
        observer_notice(project(state, 0), {1: "Mia", 2: "Kai", 3: "Bo"}, lang)
    labels = [call.args[0] for call in ui.label.call_args_list]
    assert warning in labels[0]
    assert f"P2 Mia · {card}" in labels
    assert f"P4 Bo · {card}" in labels
    assert labels[2] == ("P3 Kai · 数字3" if lang == "zh" else "P3 Kai · 3")


@pytest.mark.parametrize("replacement", [WIPE, RECOVER, num(7)])
def test_another_observers_secret_choice_never_changes_the_first_reveal(replacement):
    state, _ = commit_all(custom_state([{}, {}, {}]), {0: PEEK, 1: PEEK, 2: num(3)})
    initial = _observer_cards(project(state, 0))
    assert initial == ((1, PEEK), (2, num(3)))
    state = apply_action(state, PeekReplace(pid=1, card=replacement)).state
    assert _observer_cards(project(state, 0)) == initial
    with patch("ui.widgets.ui") as ui:
        observer_notice(project(state, 0), {}, "zh")
    assert [call.args[0] for call in ui.label.call_args_list] == ["P2 · 观察者", "P3 · 数字3"]
    assert not _observer_cards(project(state, 1))


def test_no_prompt_before_reveal_or_for_other_seats_or_after_replacement():
    state = custom_state([{}, {}, {}])
    state = apply_action(state, CommitCard(pid=1, card=WIPE)).state
    assert not _observer_cards(project(state, 0))
    state, _ = commit_all(state, {0: PEEK, 2: RECOVER})
    assert not _observer_cards(project_spectator(state))
    assert not _observer_cards(project(state, 2))
    state = apply_action(state, PeekReplace(pid=0, card=RECOVER)).state
    assert project(state, 0).my_actions
    assert not _observer_cards(project(state, 0))
