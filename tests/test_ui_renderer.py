"""Renderer tests driven by a fake widget factory (no display needed).

The renderer is duck-typed against the manatools YUI API, and the event /
table-item classes from ``manatools.aui.yui_common`` are pure Python, so a
scripted fake factory can exercise the full widget build + event loop.
"""

from unittest.mock import MagicMock, patch

import pytest

from manatools.aui.yui_common import (
    YCancelEvent,
    YEventReason,
    YItem,
    YUIDimension,
    YWidgetEvent,
)

from manaradix.module import _build_parser
from manaradix.ui.model import PageModel, Widget
from manaradix.ui.renderer import AuiRenderer


# ---------------------------------------------------------------------------
# Fake factory
# ---------------------------------------------------------------------------


class FakeWidget:
    """Mirrors the subset of the YWidget API the renderer touches."""

    def __init__(self, kind, parent=None, label=""):
        self.kind = kind
        self.parent = parent
        self.children = []
        self._items = []
        self._selected = None
        self._value = ""
        self._id = None
        self.notify_enabled = False
        self.stretch_horiz = False
        self.stretch = {}
        self.weights = {}
        self.label_text = label
        self._auto_wrap = False
        self._vpolicy = None

    def id(self):
        return self._id

    def setNotify(self, on=True):
        self.notify_enabled = on

    def setStretchable(self, dim, new_stretch):
        self.stretch[dim] = new_stretch
        if getattr(dim, "name", None) == "YD_HORIZ":
            self.stretch_horiz = new_stretch

    def setWeight(self, dim, weight):
        self.weights[dim] = weight

    def stretchable(self, dim):
        return self.stretch.get(dim, self.stretch_horiz)

    def setValue(self, value):
        self._value = value

    def value(self):
        return self._value

    def addItem(self, item):
        if isinstance(item, str):
            item = YItem(item)
        self._items.append(item)
        if item.selected():
            self._selected = item

    def select(self, item):
        self._selected = item

    def selectedItem(self):
        return self._selected

    def selectedItems(self):
        return [self._selected] if self._selected is not None else []

    def setAutoWrap(self, on=True):
        self._auto_wrap = bool(on)

    def setNotifyContextMenu(self, on=True):
        self.context_menu_enabled = bool(on)

    # -- Qt size-policy plumbing (pinned-widget support) -------------------

    def get_backend_widget(self):
        return self  # the fake acts as its own backend

    def sizePolicy(self):
        return self

    def setVerticalPolicy(self, policy):
        self._vpolicy = policy

    def setSizePolicy(self, policy):
        self._vpolicy = getattr(policy, "_vpolicy", None)

    def deleteChildren(self):
        self.children = []

    def showChild(self):
        pass


class ScriptedBackend:
    """Backend widget recording resize() calls with a stateful sizeHint.

    ``sizeHint`` returns progressively taller hints per call so tests can
    assert the window is re-fitted to the *current* page's hint after each
    rebuild, not just that a fit happened.
    """

    def __init__(self):
        self.resizes = []
        self._hint_calls = 0

    def sizeHint(self):
        self._hint_calls += 1
        return (300, 100 * self._hint_calls)

    def resize(self, size):
        self.resizes.append(size)

    def layout(self):
        return self

    def activate(self):
        pass

    def isMaximized(self):
        return False

    def isFullScreen(self):
        return False


class FakeDialog(FakeWidget):
    """Dialog whose event queue is scripted by the test."""

    def __init__(self, factory, script):
        super().__init__("dialog")
        self.factory = factory
        self.script = list(script)
        self.open_called = False
        self.destroy_called = False
        self.backend = ScriptedBackend()

    def open(self):
        self.open_called = True

    def destroy(self):
        self.destroy_called = True

    def get_backend_widget(self):
        return self.backend

    def waitForEvent(self, timeout_millisec=0):
        if not self.script:
            raise RuntimeError("event script exhausted")
        item = self.script.pop(0)
        # Callables resolve lazily so they can reference widgets created
        # during the render.
        return item(self.factory) if callable(item) else item


class FakeFactory:
    """Records every create* call and returns scripted fake widgets."""

    def __init__(self, script):
        self.script = script
        self.widgets = []
        self.dialog = None

    def _create(self, kind, parent=None, **kw):
        if kind == "dialog":
            widget = FakeDialog(self, self.script)
            self.dialog = widget
        else:
            widget = FakeWidget(kind, parent, kw.get("label", ""))
            if parent is not None:
                parent.children.append(widget)
        self.widgets.append(widget)
        return widget

    def createMainDialog(self, color_mode=None):
        return self._create("dialog")

    def createVBox(self, parent):
        return self._create("vbox", parent)

    def createHBox(self, parent):
        return self._create("hbox", parent)

    def createHeading(self, parent, label):
        return self._create("heading", parent, label=label)

    def createLabel(self, parent, text):
        return self._create("label", parent, label=text)

    def createPushButton(self, parent, label):
        return self._create("pushbutton", parent, label=label)

    def createCheckBox(self, parent, label, is_checked=False):
        widget = self._create("checkbox", parent, label=label)
        widget.setValue(is_checked)
        return widget

    def createInputField(self, parent, label):
        return self._create("inputfield", parent, label=label)

    def createComboBox(self, parent, label, editable=False):
        return self._create("combobox", parent, label=label)

    def createIntField(self, parent, label, minVal, maxVal, initialVal):
        widget = self._create("intfield", parent, label=label)
        widget.setValue(initialVal)
        return widget

    def createTable(self, parent, header):
        return self._create("table", parent)

    def createDumbTab(self, parent):
        return self._create("dumbtab", parent)

    def createReplacePoint(self, parent):
        return self._create("replacepoint", parent)

    def createFrame(self, parent, label):
        return self._create("frame", parent, label=label)

    def createImage(self, parent, imageFileName, fallBackName=None):
        return self._create("image", parent, label=imageFileName)

    def createSpacing(self, parent, dim, stretchable=False, size_px=0):
        widget = self._create("spacing", parent)
        if stretchable:
            widget.setStretchable(dim, True)
        return widget


def widgets_of(factory, kind):
    return [w for w in factory.widgets if w.kind == kind]


# ---------------------------------------------------------------------------
# Test pages
# ---------------------------------------------------------------------------


class PageA:
    title = "Page A"

    def __init__(self):
        self.clicks = 0
        self.changed = 0
        self.selected = None
        self.last_drop = None
        self.build_count = 0

    def build_model(self):
        self.build_count += 1
        return PageModel(sections=[
            {
                "title": "Actions",
                "fields": [
                    Widget.button(id="btn_go", label="Go", callback=self.on_go),
                    Widget.checkbox(
                        id="chk", label="On", checked=True, on_change=self.on_toggle,
                    ),
                    Widget.dropdown(
                        id="dd", label="Pick", options=["a", "b"],
                        selected="a", on_change=self.on_drop,
                    ),
                    Widget.spinner(
                        id="sp", label="N", value=5, min_val=0, max_val=10,
                        on_change=self.on_spin,
                    ),
                    Widget.text(id="txt", label="Desc", value="hello"),
                    Widget.label(id="lbl", text="some text", wrap=True),
                    Widget.image(id="img", path="/tmp/manaradix.svg"),
                    Widget.tree(
                        id="tbl",
                        rows=[
                            {"ID": "s1", "Type": "manual"},
                            {"ID": "s2", "Type": "timed"},
                        ],
                        selectable=True,
                        on_select=self.on_select,
                    ),
                ],
            },
        ])

    def on_go(self):
        self.clicks += 1

    def on_toggle(self, value=None):
        self.changed += 1
        self.last_toggle = value

    def on_drop(self, value=None):
        self.changed += 1
        self.last_drop = value

    def on_spin(self, value=None):
        self.changed += 1
        self.last_spin = value

    def on_select(self, row):
        self.selected = row


class PageB:
    title = "Page B"

    def build_model(self):
        return PageModel(sections=[{"title": "Info", "fields": []}])


class NavPage:
    """Page whose button navigates to the target page."""

    page_id = "nav"
    title = "Nav"

    def __init__(self):
        self.build_count = 0

    def build_model(self):
        self.build_count += 1
        return PageModel(sections=[
            {
                "title": "Actions",
                "fields": [
                    Widget.button(id="btn_go", label="Go", callback=self.on_go),
                ],
            },
        ])

    def on_go(self):
        self.renderer.navigate(TargetPage.page_id)


class TargetPage:
    page_id = "target"
    title = "Target"

    def __init__(self):
        self.build_count = 0

    def build_model(self):
        self.build_count += 1
        return PageModel(sections=[{"title": "Info", "fields": []}])


def make_renderer(pages, script):
    factory = FakeFactory(script)
    return AuiRenderer(pages, factory=factory), factory


# ---------------------------------------------------------------------------
# Widget build
# ---------------------------------------------------------------------------


class TestBuild:
    def test_full_widget_tree(self) -> None:
        page = PageA()
        renderer, factory = make_renderer([page], [YCancelEvent()])
        renderer.run()

        assert factory.dialog.open_called
        assert factory.dialog.destroy_called

        # Replace point got a vbox with heading + sections
        rp = widgets_of(factory, "replacepoint")[0]
        assert rp.children and rp.children[0].kind == "vbox"

        # Every descriptor id was assigned to the matching widget
        assert widgets_of(factory, "pushbutton")[0]._id == "btn_go"
        assert widgets_of(factory, "checkbox")[0]._id == "chk"
        assert widgets_of(factory, "combobox")[0]._id == "dd"
        assert widgets_of(factory, "intfield")[0]._id == "sp"
        assert widgets_of(factory, "inputfield")[0]._id == "txt"
        assert widgets_of(factory, "table")[0]._id == "tbl"

    def test_tree_maps_to_table(self) -> None:
        page = PageA()
        renderer, factory = make_renderer([page], [YCancelEvent()])
        renderer.run()

        table = widgets_of(factory, "table")[0]
        header = renderer._table_headers[table]
        assert header.columns() == 2
        assert header.header(0) == "ID"
        assert header.header(1) == "Type"
        assert len(table._items) == 2
        assert table._items[0].cell(0).label() == "s1"
        assert table._items[1].cell(1).label() == "timed"

    def test_selectable_wires_handler(self) -> None:
        page = PageA()
        renderer, factory = make_renderer([page], [YCancelEvent()])
        renderer.run()
        table = widgets_of(factory, "table")[0]
        assert table.notify_enabled is True
        assert renderer._handlers["tbl"][0] == "tree"

    def test_selected_row_marks_matching_item(self) -> None:
        """A selectable table renders its previously selected row already
        selected, so the post-callback page rebuild restores the highlight
        instead of wiping it (the backends apply YTableItem.selected() on
        insert)."""
        class Page:
            title = "P"

            def build_model(self):
                return PageModel(sections=[{
                    "title": "S",
                    "fields": [Widget.tree(
                        id="t",
                        rows=[{"ID": "s1", "Type": "manual"},
                              {"ID": "s2", "Type": "timed"}],
                        selectable=True,
                        on_select=lambda row: None,
                        selected_row={"ID": "s2"},
                    )],
                }])

        renderer, factory = make_renderer([Page()], [YCancelEvent()])
        renderer.run()
        table = widgets_of(factory, "table")[0]
        assert table._items[0].selected() is False
        assert table._items[1].selected() is True
        assert table.selectedItem().cell(0).label() == "s2"

    def test_selected_row_subset_match(self) -> None:
        """Matching uses the natural key only: other columns may change
        between builds (state, timestamps) without losing the selection."""
        class Page:
            title = "P"

            def build_model(self):
                return PageModel(sections=[{
                    "title": "S",
                    "fields": [Widget.tree(
                        id="t",
                        rows=[{"Subvolume": "/", "State": "ok"},
                              {"Subvolume": "/home", "State": "failed"}],
                        selectable=True,
                        on_select=lambda row: None,
                        selected_row={"Subvolume": "/home"},
                    )],
                }])

        renderer, factory = make_renderer([Page()], [YCancelEvent()])
        renderer.run()
        table = widgets_of(factory, "table")[0]
        assert table.selectedItem().cell(0).label() == "/home"

    def test_selected_row_no_match_selects_nothing(self) -> None:
        class Page:
            title = "P"

            def build_model(self):
                return PageModel(sections=[{
                    "title": "S",
                    "fields": [Widget.tree(
                        id="t",
                        rows=[{"ID": "s1"}],
                        selectable=True,
                        on_select=lambda row: None,
                        selected_row={"ID": "gone"},
                    )],
                }])

        renderer, factory = make_renderer([Page()], [YCancelEvent()])
        renderer.run()
        table = widgets_of(factory, "table")[0]
        assert table.selectedItem() is None

    def test_not_selectable_registers_no_handler(self) -> None:
        class Page:
            title = "P"

            def build_model(self):
                return PageModel(sections=[{
                    "title": "S",
                    "fields": [Widget.tree(id="t", rows=[{"A": "1"}])],
                }])

        renderer, factory = make_renderer([Page()], [YCancelEvent()])
        renderer.run()
        assert "t" not in renderer._handlers

    def test_table_stretches_horizontally(self) -> None:
        page = PageA()
        renderer, factory = make_renderer([page], [YCancelEvent()])
        renderer.run()
        table = widgets_of(factory, "table")[0]
        assert table.stretch_horiz is True  # fills the section frame width

    def test_image_renders_with_path(self) -> None:
        page = PageA()
        renderer, factory = make_renderer([page], [YCancelEvent()])
        renderer.run()
        images = widgets_of(factory, "image")
        assert len(images) == 1
        assert images[0].label_text == "/tmp/manaradix.svg"

    def test_wrapped_label_enables_autowrap(self) -> None:
        page = PageA()
        renderer, factory = make_renderer([page], [YCancelEvent()])
        renderer.run()
        labels = widgets_of(factory, "label")
        assert labels[0]._auto_wrap is True

    def test_all_fields_pinned_vertically(self) -> None:
        """A grown window must not inflate the inner controls: every
        field kind keeps content height, top-aligned, so the page does
        not reflow its controls into the middle."""
        page = PageA()
        renderer, factory = make_renderer([page], [YCancelEvent()])
        renderer.run()

        kinds = ("label", "heading", "image", "pushbutton", "checkbox",
                 "combobox", "inputfield", "intfield", "table")
        for kind in kinds:
            for widget in widgets_of(factory, kind):
                assert widget.stretch[YUIDimension.YD_VERT] is False, (
                    f"{kind} not pinned vertically"
                )

    def test_table_still_stretches_horizontally(self) -> None:
        """Tables keep the horizontal stretch (they fill the section
        width) while their vertical axis is pinned."""
        page = PageA()
        renderer, factory = make_renderer([page], [YCancelEvent()])
        renderer.run()
        table = widgets_of(factory, "table")[0]
        assert table.stretch_horiz is True
        assert table.stretch[YUIDimension.YD_VERT] is False

    def test_horizontal_section_renders_hbox(self) -> None:
        """A section with ``"horizontal": True`` lays its fields out side
        by side instead of stacking them."""
        page = PageA()
        page.build_model = lambda: PageModel(sections=[
            {
                "title": "Row",
                "horizontal": True,
                "fields": [
                    Widget.button(id="b1", label="One", callback=lambda: None),
                    Widget.button(id="b2", label="Two", callback=lambda: None),
                ],
            },
        ])
        renderer, factory = make_renderer([page], [YCancelEvent()])
        renderer.run()
        frame = widgets_of(factory, "frame")[0]
        assert frame.children[0].kind == "hbox"
        buttons = widgets_of(factory, "pushbutton")
        assert [b._id for b in buttons] == ["b1", "b2"]

    def test_page_content_ends_with_stretch_spacer(self) -> None:
        """A stretchable spacer is appended to the page content so extra
        vertical space collects below it instead of inflating sections."""
        page = PageA()
        renderer, factory = make_renderer([page], [YCancelEvent()])
        renderer.run()
        content = widgets_of(factory, "replacepoint")[0].children[0]
        spacer = content.children[-1]
        assert spacer.kind == "spacing"
        assert spacer.stretch[YUIDimension.YD_VERT] is True

    def test_pinned_widgets_get_fixed_qt_policy(self) -> None:
        """Qt labels grow with a Preferred policy even when not stretchable;
        pinned widgets must get a Fixed vertical policy on their backend."""
        from PySide6 import QtWidgets

        page = PageA()
        renderer, factory = make_renderer([page], [YCancelEvent()])
        renderer.run()

        fixed = QtWidgets.QSizePolicy.Policy.Fixed
        for label in widgets_of(factory, "label"):
            if getattr(label, "_auto_wrap", False):
                # Wrapped labels stay un-pinned: they must re-wrap (and
                # grow taller) when their cell narrows in uniform grids.
                assert label._vpolicy is None
            else:
                assert label._vpolicy == fixed
        for heading in widgets_of(factory, "heading"):  # app heading only
            assert heading._vpolicy == fixed
        assert widgets_of(factory, "image")[0]._vpolicy == fixed
        # tables keep the backend's own (Preferred) policy: they stay at
        # natural height but compress with scrollbars when the window is
        # smaller than the content, so nothing overflows the monitor
        for table in widgets_of(factory, "table"):
            assert table._vpolicy is None


class TestColumnLayout:
    def test_pinned_sections_land_in_columns(self) -> None:
        class Page:
            title = "P"

            def build_model(self):
                return PageModel(columns=2, sections=[
                    {"title": "Left A", "column": 0, "fields": [Widget.label(text="a")]},
                    {"title": "Right B", "column": 1, "fields": [Widget.label(text="b")]},
                ])

        renderer, factory = make_renderer([Page()], [YCancelEvent()])
        renderer.run()

        content = widgets_of(factory, "replacepoint")[0].children[0]
        row = content.children[0]  # no heading anymore: hbox first
        assert row.kind == "hbox"
        assert [c.kind for c in row.children] == ["vbox", "vbox"]
        left, right = row.children
        assert left.children[0].label_text == "Left A"
        assert right.children[0].label_text == "Right B"

    def test_columns_end_with_stretch_spacer(self) -> None:
        """The row stretches the columns to its full height; each column
        ends with a stretchable spacer so its content stays top-aligned
        instead of inflating the frames (centering their controls)."""
        class Page:
            title = "P"

            def build_model(self):
                return PageModel(columns=2, sections=[
                    {"title": "Left A", "column": 0,
                     "fields": [Widget.label(text="a")]},
                    {"title": "Right B", "column": 1,
                     "fields": [Widget.label(text="b")]},
                ])

        renderer, factory = make_renderer([Page()], [YCancelEvent()])
        renderer.run()
        row = widgets_of(factory, "replacepoint")[0].children[0].children[0]
        assert row.kind == "hbox"
        for column in row.children:
            spacer = column.children[-1]
            assert spacer.kind == "spacing"
            assert spacer.stretch.get(YUIDimension.YD_VERT) is True

    def test_unpinned_section_fills_shortest_column(self) -> None:
        class Page:
            title = "P"

            def build_model(self):
                return PageModel(columns=2, sections=[
                    {"title": "Tall", "column": 0,
                     "fields": [Widget.label(text="1")] * 4},
                    {"title": "Free", "fields": [Widget.label(text="x")]},
                ])

        renderer, factory = make_renderer([Page()], [YCancelEvent()])
        renderer.run()

        row = widgets_of(factory, "replacepoint")[0].children[0].children[0]
        # "Free" (1 field) joins column 1 (0 fields), not column 0 (4).
        assert row.children[1].children[0].label_text == "Free"

    def test_single_column_default_unaffected(self) -> None:
        page = PageA()
        renderer, factory = make_renderer([page], [YCancelEvent()])
        renderer.run()
        content = widgets_of(factory, "replacepoint")[0].children[0]
        assert all(c.kind != "hbox" for c in content.children)


# ---------------------------------------------------------------------------
# Application icon
# ---------------------------------------------------------------------------


class TestAppIcon:
    def test_sets_icon_from_logo_path(self) -> None:
        renderer = AuiRenderer([])
        fake_app = MagicMock()
        with patch("manaradix.ui.renderer.logo_path", return_value="/x/manaradix.svg"), \
             patch("manatools.aui.yui.YUI.application", return_value=fake_app):
            renderer._set_app_icon()
        # The absolute path is passed straight through: the Qt resolver
        # treats bare names as theme icons, not files.
        fake_app.setApplicationIcon.assert_called_once_with("/x/manaradix.svg")

    def test_no_logo_skips_icon(self) -> None:
        renderer = AuiRenderer([])
        with patch("manaradix.ui.renderer.logo_path", return_value=None), \
             patch("manatools.aui.yui.YUI.application") as mock_app:
            renderer._set_app_icon()
        mock_app.assert_not_called()

    def test_icon_failure_is_cosmetic(self) -> None:
        renderer = AuiRenderer([])
        with patch("manaradix.ui.renderer.logo_path", return_value="/x/manaradix.svg"), \
             patch("manatools.aui.yui.YUI.application",
                   side_effect=RuntimeError("no app")):
            renderer._set_app_icon()  # must not raise


class TestDesktopFileName:
    def test_sets_reverse_dns_app_id(self) -> None:
        renderer = AuiRenderer([])
        fake_app = MagicMock()
        with patch("manatools.aui.yui.YUI.application", return_value=fake_app):
            renderer._set_desktop_file_name()
        assert fake_app.desktop_file_name == "org.mageia.manaradix"

    def test_failure_is_cosmetic(self) -> None:
        renderer = AuiRenderer([])
        with patch("manatools.aui.yui.YUI.application",
                   side_effect=RuntimeError("no app")):
            renderer._set_desktop_file_name()  # must not raise


# ---------------------------------------------------------------------------
# Event dispatch
# ---------------------------------------------------------------------------


def btn_activated(factory):
    return YWidgetEvent(widgets_of(factory, "pushbutton")[0], YEventReason.Activated)


def chk_changed(factory):
    return YWidgetEvent(widgets_of(factory, "checkbox")[0], YEventReason.ValueChanged)


def dd_changed(factory):
    return YWidgetEvent(widgets_of(factory, "combobox")[0], YEventReason.SelectionChanged)


def sp_changed(factory):
    return YWidgetEvent(widgets_of(factory, "intfield")[0], YEventReason.ValueChanged)


def table_selected(factory):
    table = widgets_of(factory, "table")[0]
    table.select(table._items[1])
    return YWidgetEvent(table, YEventReason.SelectionChanged)


def table_activated(factory):
    """Double click / Enter on a row (python-manatools >= 0.99.5)."""
    table = widgets_of(factory, "table")[0]
    table.select(table._items[1])
    return YWidgetEvent(table, YEventReason.Activated)


def tab_switched(factory):
    tabs = widgets_of(factory, "dumbtab")[0]
    tabs.select(tabs._items[1])
    return YWidgetEvent(tabs, YEventReason.Activated)


class TestDispatch:
    def test_button_calls_callback_and_rebuilds(self) -> None:
        page = PageA()
        renderer, factory = make_renderer([page], [btn_activated, YCancelEvent()])
        renderer.run()
        assert page.clicks == 1
        assert page.build_count == 2  # initial render + rebuild after callback

    def test_checkbox_on_change(self) -> None:
        page = PageA()
        renderer, factory = make_renderer([page], [chk_changed, YCancelEvent()])
        renderer.run()
        assert page.changed == 1
        # The callback receives the checkbox's current value.
        assert page.last_toggle is True

    def test_dropdown_on_change(self) -> None:
        page = PageA()
        renderer, factory = make_renderer([page], [dd_changed, YCancelEvent()])
        renderer.run()
        assert page.changed == 1
        # The callback receives the combo box's current value.
        assert page.last_drop == "a"

    def test_spinner_on_change(self) -> None:
        page = PageA()
        renderer, factory = make_renderer([page], [sp_changed, YCancelEvent()])
        renderer.run()
        assert page.changed == 1
        # The callback receives the int field's current value.
        assert page.last_spin == 5

    def test_tree_selection_reconstructs_row(self) -> None:
        page = PageA()
        renderer, factory = make_renderer([page], [table_selected, YCancelEvent()])
        renderer.run()
        assert page.selected == {"ID": "s2", "Type": "timed"}

    def test_tree_activation_counts_as_selection(self) -> None:
        """A row activation must sync the page's selection: on GTK, Enter
        on a focused, not yet selected row selects it and posts only
        Activated — ignoring it leaves the page acting on the old row."""
        page = PageA()
        renderer, factory = make_renderer([page], [table_activated, YCancelEvent()])
        renderer.run()
        assert page.selected == {"ID": "s2", "Type": "timed"}

    def test_tab_switch_renders_target_page(self) -> None:
        renderer, factory = make_renderer(
            [PageA(), PageB()], [tab_switched, YCancelEvent()]
        )
        renderer.run()
        # Only the persistent app heading exists: per-page headings are
        # dropped (the tab bar carries the page title).
        headings = widgets_of(factory, "heading")
        assert [h.label_text for h in headings] == ["Manaradix"]

    def test_cancel_closes_dialog(self) -> None:
        renderer, factory = make_renderer([PageA()], [YCancelEvent()])
        renderer.run()
        assert factory.dialog.destroy_called

    def test_unregistered_widget_is_ignored(self) -> None:
        page = PageA()
        stray = FakeWidget("stray")

        def stray_event(factory):
            return YWidgetEvent(stray, YEventReason.Activated)

        renderer, factory = make_renderer([page], [stray_event, YCancelEvent()])
        renderer.run()
        assert page.clicks == 0
        assert page.build_count == 1  # no rebuild

    def test_rebuild_preserves_tabs(self) -> None:
        renderer, factory = make_renderer(
            [PageA(), PageB()], [btn_activated, YCancelEvent()]
        )
        renderer.run()
        tabs = widgets_of(factory, "dumbtab")[0]
        assert len(tabs._items) == 2


class TestNavigate:
    def test_navigate_renders_target_page(self) -> None:
        nav, target = NavPage(), TargetPage()
        renderer, factory = make_renderer([nav, target], [YCancelEvent()])
        renderer.run()
        assert renderer.navigate("target")
        assert renderer._current_index == 1
        tabs = widgets_of(factory, "dumbtab")[0]
        assert tabs.selectedItem().label() == "Target"

    def test_button_callback_can_navigate(self) -> None:
        nav, target = NavPage(), TargetPage()
        renderer, factory = make_renderer([nav, target], [btn_activated, YCancelEvent()])
        renderer.run()
        # The click navigated to the target page; the post-dispatch
        # rebuild then re-rendered the (new) current page.
        assert renderer._current_index == 1
        assert target.build_count == 3  # startup fit + navigate + rebuild
        tabs = widgets_of(factory, "dumbtab")[0]
        assert tabs.selectedItem().label() == "Target"

    def test_navigate_unknown_id_returns_false(self) -> None:
        nav, target = NavPage(), TargetPage()
        renderer, factory = make_renderer([nav, target], [YCancelEvent()])
        renderer.run()
        assert renderer.navigate("nope") is False
        assert renderer._current_index == 0

    def test_navigate_before_run_is_noop(self) -> None:
        renderer = AuiRenderer([NavPage(), TargetPage()])
        assert renderer.navigate("target") is False


# ---------------------------------------------------------------------------
# CLI frontend choices
# ---------------------------------------------------------------------------


class TestFrontendChoices:
    def test_web_is_rejected(self) -> None:
        import pytest

        with pytest.raises(SystemExit):
            _build_parser().parse_args(["--frontend", "web"])


# ---------------------------------------------------------------------------
# Window fit after rebuilds
# ---------------------------------------------------------------------------


class TestGridLayout:
    """PageModel.rows: explicit row/column placement with 50/50 cells."""

    @staticmethod
    def _table(id):
        return Widget.tree(id=id, rows=[{"Col": "v"}])

    def _grid_model(self):
        return PageModel(
            sections=[
                {"id": "full_a", "title": "Full A", "fields": [self._table("a")]},
                {"id": "full_b", "title": "Full B", "fields": [self._table("b")]},
                {"id": "left", "title": "Left", "fields": [self._table("l")]},
                {"id": "right1", "title": "Right 1", "fields": [Widget.label(id="r1", text="r1")]},
                {"id": "right2", "title": "Right 2", "fields": [self._table("r2")]},
            ],
            columns=2,
            rows=[
                ["full_a"],
                ["full_b"],
                ["left", ["right1", "right2"]],
            ],
        )

    def _rows(self, model):
        factory = FakeFactory([YCancelEvent()])
        renderer = AuiRenderer([self.GridPage(model)], factory=factory)
        renderer.run()
        content = renderer._replace_point.children[0]  # page VBox
        return [w for w in content.children if w.kind == "hbox"]

    class GridPage:
        title = "Grid"

        def __init__(self, model):
            self._model = model

        def build_model(self):
            return self._model

    def test_rows_become_hbox_rows(self) -> None:
        factory = FakeFactory([YCancelEvent()])
        page = self.GridPage(self._grid_model())
        renderer = AuiRenderer([page], factory=factory)
        renderer.run()
        content = renderer._replace_point.children[0]  # page VBox
        rows = [w for w in content.children if w.kind == "hbox"]
        assert len(rows) == 3
        # row 1: one cell spanning full width
        assert [c.kind for c in rows[0].children] == ["vbox"]
        # row 3: two cells; second stacks two sections then a spacer
        row3 = rows[2]
        assert [c.kind for c in row3.children] == ["vbox", "vbox"]
        stacked = row3.children[1].children
        assert [f.label_text for f in stacked[:2]] == ["Right 1", "Right 2"]
        # every cell is horizontally stretchable AND weight 1 -> exact
        # 50/50 split (weights map to QBoxLayout stretch factors)
        for row in rows:
            for cell in row.children:
                assert cell.stretch.get(YUIDimension.YD_HORIZ) is True
                assert cell.weights.get(YUIDimension.YD_HORIZ) == 1

    def test_rows_share_vertical_height_equally(self) -> None:
        """Grid rows carry equal vertical weights: with 4 rows each is
        capped at 25% of the window height, so a maximized window never
        overflows the monitor."""
        factory = FakeFactory([YCancelEvent()])
        page = self.GridPage(self._grid_model())
        renderer = AuiRenderer([page], factory=factory)
        renderer.run()
        content = renderer._replace_point.children[0]  # page VBox
        rows = [w for w in content.children if w.kind == "hbox"]
        assert len(rows) == 3
        for row in rows:
            assert row.weights.get(YUIDimension.YD_VERT) == 1

    def test_cells_top_align_with_spacer(self) -> None:
        """Every grid cell ends with a stretchable spacer so its content
        stays top-aligned and the row's leftover height collects below
        it instead of inflating the frames."""
        factory = FakeFactory([YCancelEvent()])
        page = self.GridPage(self._grid_model())
        renderer = AuiRenderer([page], factory=factory)
        renderer.run()
        content = renderer._replace_point.children[0]  # page VBox
        rows = [w for w in content.children if w.kind == "hbox"]
        for row in rows:
            for cell in row.children:
                spacer = cell.children[-1]
                assert spacer.kind == "spacing"
                assert spacer.stretch.get(YUIDimension.YD_VERT) is True

    def test_compact_row_keeps_natural_height(self) -> None:
        """A row with only fixed-height controls (buttons, labels) gets
        no vertical weight and no spacer, so it stays at its natural
        height instead of taking an equal share and leaving a blank band
        under the controls."""
        model = self._grid_model()
        model.sections.append({
            "id": "bar", "title": "Bar", "horizontal": True,
            "fields": [Widget.button(id="go", label="Go"), Widget.label(text="x")],
        })
        model.rows.insert(0, ["bar"])
        rows = self._rows(model)
        bar, content_rows = rows[0], rows[1:]
        assert YUIDimension.YD_VERT not in bar.weights
        assert all(c.kind != "spacing" for c in bar.children[0].children)
        for row in content_rows:
            assert row.weights.get(YUIDimension.YD_VERT) == 1

    def test_row_grows_when_any_cell_section_grows(self) -> None:
        """One growing section anywhere in the row (even stacked under a
        label-only section) keeps the row weighted."""
        rows = self._rows(self._grid_model())
        assert rows[2].weights.get(YUIDimension.YD_VERT) == 1

    def test_pie_section_grows(self) -> None:
        model = PageModel(
            sections=[{"id": "p", "title": "P", "fields": [Widget.pie(slices=[])]}],
            rows=[["p"]],
        )
        assert self._rows(model)[0].weights.get(YUIDimension.YD_VERT) == 1

    def test_grid_page_has_no_bottom_spacer(self) -> None:
        """Grid pages skip the page-level bottom spacer: their rows fill
        the window (each sharing the height equally)."""
        factory = FakeFactory([YCancelEvent()])
        page = self.GridPage(self._grid_model())
        renderer = AuiRenderer([page], factory=factory)
        renderer.run()
        content = renderer._replace_point.children[0]  # page VBox
        assert not any(c.kind == "spacing" for c in content.children)

    def test_unknown_section_id_skipped(self) -> None:
        factory = FakeFactory([YCancelEvent()])
        model = PageModel(
            sections=[{"id": "known", "title": "K", "fields": []}],
            rows=[["known", "missing"], ["missing"]],
        )
        renderer = AuiRenderer([self.GridPage(model)], factory=factory)
        renderer.run()  # must not raise


class TestWindowFit:
    def test_fits_after_initial_render(self) -> None:
        renderer, factory = make_renderer([PageA()], [YCancelEvent()])
        renderer.run()
        assert factory.dialog.backend.resizes == [(300, 100)]

    def test_fits_after_button_rebuild(self) -> None:
        renderer, factory = make_renderer([PageA()], [btn_activated, YCancelEvent()])
        renderer.run()
        # initial render + rebuild after the callback; each fit uses the
        # current content's size hint
        assert factory.dialog.backend.resizes == [(300, 100), (300, 200)]

    def test_fits_after_tab_switch(self) -> None:
        renderer, factory = make_renderer(
            [PageA(), PageB()], [tab_switched, YCancelEvent()]
        )
        renderer.run()
        # first paint still fits the dashboard's own hint
        assert factory.dialog.backend.resizes[0] == (300, 100)
        # the startup pass sized the window to the largest page's hint
        assert (300, 700) in factory.dialog.backend.resizes
        largest_fit = factory.dialog.backend.resizes.index((300, 700))
        # the swap re-fits the window to the target page's hint
        assert factory.dialog.backend.resizes[-1] == (300, 800)
        assert largest_fit < factory.dialog.backend.resizes.index((300, 800))

    def test_startup_fits_largest_page(self) -> None:
        """UX: the window opens at the largest tab's size, not the
        dashboard's — switching tabs then never resizes it."""
        renderer, factory = make_renderer([PageA(), PageB()], [YCancelEvent()])
        renderer.run()
        assert factory.dialog.backend.resizes[-1] == (300, 700)

    def test_single_page_skips_startup_pass(self) -> None:
        renderer, factory = make_renderer([PageA()], [YCancelEvent()])
        renderer.run()
        # no extra warm-up renders or resizes for a one-page app
        assert factory.dialog.backend.resizes == [(300, 100)]

    def test_fit_clamps_to_screen(self) -> None:
        """A window never opens larger than the monitor: the fit resize
        is clamped to the screen's available geometry."""
        class ScreenBackend(ScriptedBackend):
            def screen(self):
                class FakeScreen:
                    def availableGeometry(self):
                        class Geo:
                            def width(self):
                                return 200

                            def height(self):
                                return 150

                        return Geo()

                return FakeScreen()

        class ScreenDialog(FakeDialog):
            def __init__(self, factory, script):
                super().__init__(factory, script)
                self.backend = ScreenBackend()

        class ScreenFactory(FakeFactory):
            def _create(self, kind, parent=None, **kw):
                if kind == "dialog":
                    widget = ScreenDialog(self, self.script)
                    self.dialog = widget
                else:
                    widget = FakeWidget(kind, parent, kw.get("label", ""))
                    if parent is not None:
                        parent.children.append(widget)
                self.widgets.append(widget)
                return widget

        factory = ScreenFactory([YCancelEvent()])
        AuiRenderer([PageA()], factory=factory).run()
        # (300, 100) hint clamped to the 200px-wide screen
        assert factory.dialog.backend.resizes == [(200, 100)]

    def test_backend_without_fit_api_is_noop(self) -> None:
        class PlainDialog(FakeDialog):
            pass

        PlainDialog.get_backend_widget = None  # e.g. curses backend

        factory = FakeFactory([YCancelEvent()])
        factory.dialog = PlainDialog(factory, factory.script)
        # Make createMainDialog return the plain dialog
        factory.createMainDialog = lambda color_mode=None: factory.dialog

        renderer = AuiRenderer([PageA()], factory=factory)
        renderer.run()  # must not raise
        assert renderer._dialog is factory.dialog


# ---------------------------------------------------------------------------
# Pie charts
# ---------------------------------------------------------------------------


class FakeChartPie(FakeWidget):
    """Records the YChartPie calls the renderer makes."""

    def __init__(self, parent, label):
        super().__init__("chartpie", parent, label)
        self.slices = []
        self.donut_ratio = 0.0
        self.center_text = ""

    def setSlices(self, slices):
        self.slices = list(slices)

    def setDonutRatio(self, ratio):
        self.donut_ratio = ratio

    def setCenterText(self, text):
        self.center_text = text


class ChartFactory(FakeFactory):
    """FakeFactory with chart support (python-manatools 0.99.4+ / main)."""

    def createChartPie(self, parent, label=""):
        widget = FakeChartPie(parent, label)
        parent.children.append(widget)
        self.widgets.append(widget)
        return widget


class PiePage:
    title = "Pie"

    def __init__(self, slices):
        self.slices = slices

    def build_model(self):
        return PageModel(sections=[{
            "title": "Usage",
            "fields": [
                Widget.pie(
                    id="pie",
                    label="/",
                    slices=self.slices,
                    center_text="42.0% used",
                    donut_ratio=0.5,
                    value_format=lambda v: f"{v:.0f} B",
                ),
            ],
        }])


_PIE_SLICES = [
    {"label": "Data", "value": 30, "color": "#0072b2"},
    {"label": "Free", "value": 10},
]


class TestPie:
    def test_pie_maps_to_chart(self) -> None:
        factory = ChartFactory([YCancelEvent()])
        AuiRenderer([PiePage(_PIE_SLICES)], factory=factory).run()

        chart = widgets_of(factory, "chartpie")[0]
        assert chart._id == "pie"
        assert chart.label_text == "/"
        assert chart.slices == [("Data", 30, "#0072b2"), ("Free", 10, None)]
        assert chart.donut_ratio == 0.5
        assert chart.center_text == "42.0% used"
        assert chart._format_value(7) == "7 B"
        assert not widgets_of(factory, "table")

    def test_pie_is_pinned_at_natural_height(self) -> None:
        """Left stretchable, the grid hands the chart only its minimum
        size (a 64 px pie with the legend elided) — it must be pinned."""
        factory = ChartFactory([YCancelEvent()])
        renderer = AuiRenderer([PiePage(_PIE_SLICES)], factory=factory)
        renderer.run()
        chart = widgets_of(factory, "chartpie")[0]
        assert chart.stretch[YUIDimension.YD_VERT] is False
        assert chart in renderer._pinned
        assert chart._vpolicy is not None  # Fixed Qt policy applied

    def test_without_chart_support_falls_back_to_table(self) -> None:
        renderer, factory = make_renderer([PiePage(_PIE_SLICES)], [YCancelEvent()])
        renderer.run()

        table = widgets_of(factory, "table")[0]
        assert table._id == "pie"
        header = renderer._table_headers[table]
        assert [header.header(i) for i in range(header.columns())] == ["Section", "Size", "%"]
        assert [table._items[0].cell(i).label() for i in range(3)] == ["Data", "30 B", "75.0%"]
        assert [table._items[1].cell(i).label() for i in range(3)] == ["Free", "10 B", "25.0%"]

    def test_empty_slices_show_no_data_label(self) -> None:
        factory = ChartFactory([YCancelEvent()])
        AuiRenderer([PiePage([])], factory=factory).run()
        assert not widgets_of(factory, "chartpie")
        from manaradix.i18n import _

        assert any(w.label_text == _("(no data)") for w in widgets_of(factory, "label"))

    def test_value_format_reaches_real_chart_legend(self) -> None:
        """The _format_value override is honoured by the real chart base."""
        common = pytest.importorskip("manatools.aui.yui_common")
        if not hasattr(common, "YChartPieBase"):
            pytest.skip("python-manatools without chart support")
        chart = common.YChartPieBase()
        chart._format_value = lambda v: f"{v:.0f} B"
        chart.setSlices([("Data", 30), ("Free", 10)])
        assert [row[2] for row in chart._legend_rows()] == ["30 B", "10 B"]
        assert chart._slice_tooltip(0) == "Data: 30 B (75.0%)"


# ---------------------------------------------------------------------------
# Context menus (python-manatools main; absent from 0.99.x releases)
# ---------------------------------------------------------------------------


class _Reason:
    """Stand-in for YEventReason members older manatools lacks."""

    def __init__(self, name):
        self.name = name


class _Type:
    def __init__(self, name):
        self.name = name


class FakeWidgetEvent:
    def __init__(self, widget, reason):
        self._widget = widget
        self._reason = _Reason(reason)

    def eventType(self):
        return _Type("WidgetEvent")

    def widget(self):
        return self._widget

    def reason(self):
        return self._reason


class FakeMenuEvent:
    def __init__(self, item, widget):
        self._item = item
        self._widget = widget

    def eventType(self):
        return _Type("MenuEvent")

    def item(self):
        return self._item

    def widget(self):
        return self._widget


class FakeApp:
    def __init__(self):
        self.opened = []

    def openContextMenu(self, root):
        self.opened.append(root)
        return True


class MenuPage:
    title = "Menu"

    def __init__(self):
        self.selected = None
        self.deleted = []
        self.build_count = 0

    def build_model(self):
        self.build_count += 1
        return PageModel(sections=[{
            "title": "Rows",
            "fields": [
                Widget.tree(
                    id="tbl",
                    rows=[{"ID": "s1"}, {"ID": "s2"}],
                    selectable=True,
                    on_select=self.on_select,
                    context_menu=[
                        Widget.menu_item(label="Delete", callback=self.on_delete),
                        None,
                        Widget.menu_item(
                            label="Export", callback=self.on_delete,
                            enabled=False,
                        ),
                    ],
                ),
            ],
        }])

    def on_select(self, row):
        self.selected = row

    def on_delete(self):
        self.deleted.append(self.selected["ID"])


def _context_requested(factory):
    table = widgets_of(factory, "table")[-1]
    table.select(table._items[1])
    return FakeWidgetEvent(table, "ContextMenuActivated")


class TestContextMenu:
    def _renderer(self, script):
        page = MenuPage()
        renderer, factory = make_renderer([page], script)
        app = FakeApp()
        renderer._application = lambda: app
        return page, renderer, factory, app

    def test_table_asks_for_context_menu_events(self) -> None:
        _page, renderer, factory, _app = self._renderer([YCancelEvent()])
        renderer.run()
        assert widgets_of(factory, "table")[-1].context_menu_enabled is True

    def test_tables_without_menu_are_left_alone(self) -> None:
        renderer, factory = make_renderer([PageA()], [YCancelEvent()])
        renderer.run()
        table = widgets_of(factory, "table")[-1]
        assert not hasattr(table, "context_menu_enabled")

    def test_request_selects_row_and_opens_menu_without_rebuild(self) -> None:
        page, renderer, _factory, app = self._renderer(
            [_context_requested, YCancelEvent()]
        )
        renderer.run()
        assert page.selected == {"ID": "s2"}
        # Rebuilding would destroy the table the menu is anchored to.
        assert page.build_count == 1  # the initial render only
        (root,) = app.opened
        children = root._children
        assert [c.label() for c in children if not c.isSeparator()] == [
            "Delete", "Export",
        ]
        assert children[1].isSeparator()
        assert children[0].enabled() is True
        assert children[2].enabled() is False

    def test_pick_runs_callback_and_rebuilds(self) -> None:
        page = MenuPage()
        app = FakeApp()

        def picked(factory):
            table = widgets_of(factory, "table")[-1]
            return FakeMenuEvent(app.opened[0]._children[0], table)

        renderer, _factory = make_renderer(
            [page], [_context_requested, picked, YCancelEvent()]
        )
        renderer._application = lambda: app
        renderer.run()
        assert page.deleted == ["s2"]
        assert page.build_count == 2

    def test_dismissal_rebuilds_to_show_the_new_selection(self) -> None:
        def cancelled(factory):
            return FakeWidgetEvent(
                widgets_of(factory, "table")[-1], "ContextMenuCancelled"
            )

        page, renderer, _factory, _app = self._renderer(
            [_context_requested, cancelled, YCancelEvent()]
        )
        renderer.run()
        assert page.deleted == []
        assert page.build_count == 2

    def test_menu_bar_events_are_ignored(self) -> None:
        page, renderer, _factory, _app = self._renderer(
            [FakeMenuEvent(object(), None), YCancelEvent()]
        )
        renderer.run()
        assert page.build_count == 1

    def test_backend_without_context_menus_does_not_break(self) -> None:
        page, renderer, _factory, _app = self._renderer(
            [_context_requested, YCancelEvent()]
        )

        def boom():
            raise AttributeError("openContextMenu")

        renderer._application = boom
        renderer.run()  # must not raise
        assert page.selected == {"ID": "s2"}
