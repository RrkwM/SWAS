"""Daily light actions with moving scroll titles and simulated dialog overlays."""

import pytest

from sw_core import light
from sw_core.contracts import Takeover
from sw_core.state import MissionRow
from tests.test_mission import Board, context

FIRST = (("传说召唤书碎片（4~5星）", 299), ("水之召唤书(3~5星)", 550))
CLIPPED = (("水之召唤书（3~5星）", 201), ("风之召唤书(3~5星)", 455), ("未知召唤书(1~3星)", 579))
VISIBLE = (("风之召唤书(3~5星)", 261), ("未知召唤书(1~3星)", 386), ("神秘召唤书(3~5星)", 512))


class Books(Board):
    def __init__(self, *pages, width=1280):
        super().__init__(width)
        self.pages = iter(pages)
        self.rows = next(self.pages)
        self.scene = "circle"

    def items(self, field):
        assert field == "books"
        return [
            (self.spec.reads[field].parse(text), (self.width - 420, y - 17, 210, 34)) for text, y in self.rows
        ]

    def box(self, key):
        assert key == "book_tail"
        return self.items("books")[-1][1]

    def boxes(self, key):
        if key == "book":
            return [box for m, box in self.items("books") if m[1] == "未知召唤书"]
        return super().boxes(key)

    def act(self, command, *args, **kwargs):
        scene = super().act(command, *args, **kwargs)
        if command in {"scroll_books", "reveal_book"}:
            self.rows = next(self.pages)
        return scene


@pytest.mark.parametrize("width", [1280, 1680])
def test_two_swipes_require_overlapping_titles_and_visible_stock(width):
    ctx = context(width)
    ctx.panel = Books(FIRST, CLIPPED, VISIBLE, width=width)
    evidence = light._draw(ctx, light.Round())
    assert evidence["stock"] == 6 and ctx.ledger.pending
    assert ctx.panel.log == ["scroll_books", "reveal_book", "select_book", "draw", "accept_draw"]


@pytest.mark.parametrize(
    "after",
    [
        FIRST,  # bottom, no movement
        VISIBLE,  # target without any overlapping title
        (FIRST[0], FIRST[0], VISIBLE[1]),  # duplicate
        ((FIRST[0][0], 180), (FIRST[1][0], 330), VISIBLE[1]),  # inconsistent shifts
        ((FIRST[0][0], 330), VISIBLE[1]),  # opposite direction
        ((FIRST[1][0], 540), VISIBLE[1]),  # jitter
    ],
)
def test_scroll_stops_before_selecting_on_unexplained_motion(after):
    panel = Books(FIRST, after)
    assert light._choose_book(panel, panel) is None
    assert panel.log == ["scroll_books"]


def test_page_limit_and_zero_stock_do_not_select():
    panel = Books(FIRST, CLIPPED)
    panel.catalog["book_list"]["pages"] = 2
    assert light._choose_book(panel, panel) is None
    assert panel.log == ["scroll_books"]
    empty = Books(VISIBLE)
    empty.stock = 0
    assert light._choose_book(empty, empty) is None
    assert not empty.log


def test_counter_over_footer_rejected_even_if_ocr_returns_a_number():
    panel = Books(CLIPPED)
    assert panel.match("stock", panel.boxes("book")[0])
    assert light._stock(panel) is None
    panel.selected = True
    assert light._draw_quote(panel) is None


def test_selected_stock_must_match_the_visible_counter():
    ctx = context()
    ctx.panel = panel = Books(VISIBLE)
    act = panel.act

    def change(key, *args, **kwargs):
        scene = act(key, *args, **kwargs)
        if key == "select_book":
            panel.stock += 1
        return scene

    panel.act = change
    assert light._draw(ctx, light.Round()) is None
    assert panel.log == ["select_book"] and not ctx.ledger.pending


def test_rune_level_attached_to_one_slot_excludes_only_that_slot():
    panel = Board()
    first, second = (575, 403, 67, 21), (659, 403, 67, 21)
    panel.boxes = lambda key: [first, second]
    panel.items = lambda field: [(panel.spec.reads[field].parse("+12"), (577, 457, 33, 17))]
    assert light._candidate(panel) == second


@pytest.mark.parametrize("command", ["scroll_books", "reveal_book", "select_book"])
def test_book_control_revalidated_before_every_input(command):
    panel = Books(FIRST, CLIPPED, VISIBLE)
    act = panel.act

    def move(key, *args, **kwargs):
        if key == command:
            panel.rows = tuple((text, y - 8) for text, y in panel.rows)
        return act(key, *args, **kwargs)

    panel.act = move
    with pytest.raises(Takeover, match="ChangedFrame"):
        light._choose_book(panel, panel)
    assert command not in panel.log


@pytest.mark.parametrize("selected,amount", [(False, "1"), (True, "0"), (True, "3 17"), (False, "0 0")])
def test_only_idle_accepts_zero_and_only_selected_accepts_positive(selected, amount):
    ctx = context()
    ctx.panel = panel = Books(VISIBLE)
    panel.selected = selected
    match = panel.match
    panel.match = lambda field, box=None: (
        panel.spec.reads[field].parse(amount) if field == "draw_cost" else match(field, box)
    )
    assert light._draw(ctx, light.Round()) is None
    assert not panel.log and not ctx.ledger.pending


@pytest.mark.parametrize("duplicate", ["book", "draw_mana", "single", "selected", "empty"])
def test_ambiguous_paid_controls_block_input(duplicate):
    ctx = context()
    ctx.panel = panel = Books(VISIBLE)
    panel.selected = True
    boxes = panel.boxes
    panel.boxes = lambda key: boxes(key) * (2 if key == duplicate else 1)
    assert light._draw(ctx, light.Round()) is None
    assert not panel.log and not ctx.ledger.pending


@pytest.mark.parametrize("width", [1280, 1680])
@pytest.mark.parametrize("count", [0, 1, 2])
def test_only_one_launch_inside_dialog_can_enter(width, count):
    ctx = context(width)
    panel = ctx.panel
    panel.scene = "detail"
    boxes, act = panel.boxes, panel.act
    background = (width - 220, 515, 111, 40)
    panel.boxes = lambda key: boxes(key) * count + [background] if key == "launch" else boxes(key)

    def check_region(key, *args, **kwargs):
        if key == "summon":
            x, y, w, h = kwargs["restrict"]
            assert x < width // 2 < x + w < background[0] and y < 512 < y + h
        return act(key, *args, **kwargs)

    panel.act = check_region
    evidence = light.perform(ctx, "summon", MissionRow(0, 3, False), light.Round())
    assert bool(evidence) == (count == 1)
    assert panel.scene == "island"
    if count != 1:
        assert panel.log == ["cancel", "close"] and not ctx.ledger.pending
