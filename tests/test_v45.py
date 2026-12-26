"""STELLA v0.45.0 tests - the declutter build.

Core flow up front, extras behind one door, nothing removed:
the File / View / Help menu bar is replaced by ONE
"Everything else" button in the header row holding every old
action in the old order (Quit last, shortcuts unchanged),
plus the new "Run details..." entry; the six detail sections
move, widgets intact, from the main window's scroll into one
non-modal "Run details" window; the main window keeps only
the header, the Profiles tree, the checklist page and the
reduced bento page; and picking a job unfolds its section in
the Run details window without popping that window open.
"""

from pathlib import Path

import pytest

from stella.model import STELLA_VERSION, Store

ROOT = Path(__file__).resolve().parent.parent

# This file opens a MainWindow - the gui marker applies at
# module level, like test_gui.py (S36).
pytestmark = pytest.mark.gui


@pytest.fixture()
def window(qapp, seeded, settings):
    from stella.gui import MainWindow

    win = MainWindow(store=seeded, settings=settings)
    win.show()
    qapp.processEvents()
    if win._model_list_worker is not None:
        win._model_list_worker.wait(5000)
        qapp.processEvents()
    yield win
    win.close()


def test_version_is_current():
    assert STELLA_VERSION == "0.45.0"


# -- the door ------------------------------------------------------------


def test_door_button_exists_with_exact_label(window):
    assert window.door_btn.text() == "Everything else"
    assert window.door_btn.menu() is window.door_menu
    # The button sits in the header row, after the activity text.
    header = window.door_btn.parentWidget()
    assert window.activity_text.parentWidget() is header


def test_no_file_view_help_menus_remain(window):
    assert window.menuBar().actions() == []
    titles = [
        a.text() for a in window.door_menu.actions()
    ]
    for gone in ("File", "View", "Help"):
        assert gone not in titles


# Every door entry from the reachability map, in order:
# (action attribute, exact text). Quit is last.
DOOR_ENTRIES = [
    ("_menu_action_new_profile", "New profile..."),
    ("_menu_action_new_project", "New project..."),
    ("_menu_action_export", "Export project..."),
    ("_menu_action_export_project_zip",
     "Export project as single file..."),
    ("_menu_action_export_profile", "Export profile..."),
    ("_menu_action_export_profile_zip",
     "Export profile as single file..."),
    ("_menu_action_export_recipe", "Export recipe..."),
    ("_menu_action_export_adapter", "Export adapter..."),
    ("_menu_action_import", "Import package..."),
    ("_menu_action_import_zip", "Import single-file package..."),
    ("_menu_action_check", "Check package..."),
    ("_menu_action_run", "Run the picked job"),
    ("_menu_action_settings", "Settings..."),
    ("_menu_action_trash", "Trash..."),
    ("_menu_action_profiles", "Profile details..."),
    ("_menu_action_projects", "Project details..."),
    ("_menu_action_run_details", "Run details..."),
    ("_menu_action_howto", "How to Use Stella..."),
    ("_menu_action_chat", "Chat..."),
    ("_menu_action_quit", "Quit"),
]


def test_every_door_entry_present_by_attribute_and_text(window):
    actions = [
        a for a in window.door_menu.actions() if not a.isSeparator()
    ]
    assert [a.text() for a in actions] == [
        text for _attr, text in DOOR_ENTRIES
    ]
    for (attr, _text), action in zip(DOOR_ENTRIES, actions):
        assert getattr(window, attr) is action, attr
    assert actions[-1] is window._menu_action_quit


def test_door_shortcuts_unchanged(window):
    assert window._menu_action_new_profile.shortcut().toString() == "Ctrl+N"
    assert (
        window._menu_action_new_project.shortcut().toString()
        == "Ctrl+Shift+N"
    )
    assert window._menu_action_run.shortcut().toString() == "Ctrl+G"
    assert window._menu_action_howto.shortcut().toString() == "F1"
    assert window._menu_action_chat.shortcut().toString() == "F3"
    assert window._menu_action_quit.shortcut().toString() == "Ctrl+Q"


def test_door_state_refresh_unchanged(window, qapp):
    # _refresh_menu_state still greys the selection-bound entries.
    assert not window._menu_action_profiles.isEnabled()
    assert not window._menu_action_projects.isEnabled()
    window.set_session("lfm3-tool", "tool-calls")
    qapp.processEvents()
    assert window._menu_action_profiles.isEnabled()
    assert window._menu_action_projects.isEnabled()
    assert window._menu_action_run_details.isEnabled()


# -- the Run details window ----------------------------------------------


SECTION_ATTRS = [
    "dataset_section",
    "overrides_section",
    "checkpoints_section",
    "runs_section",
    "log_section",
    "sleep_section",
]


def test_run_details_window_opens_from_the_door(window, qapp):
    assert window.run_details_window.isVisible() is False
    window._menu_action_run_details.trigger()
    qapp.processEvents()
    win = window.run_details_window
    assert win.isVisible()
    assert win.windowTitle() == "Run details"
    assert win.isModal() is False
    # Opening again returns the same window, still open.
    assert window.open_run_details_window() is win
    win.close()
    qapp.processEvents()
    assert win.isVisible() is False


def test_run_details_window_contains_all_six_sections(window):
    win = window.run_details_window
    sections = [getattr(window, attr) for attr in SECTION_ATTRS]
    for section in sections:
        assert section.window() is win
    # Same order as the old scroll: Dataset, Run overrides,
    # Checkpoints, Past runs, Training log, Sleep cycles.
    layout = win.content_layout
    in_layout = [
        layout.itemAt(i).widget() for i in range(layout.count())
    ]
    assert [s for s in in_layout if s in sections] == sections
    # The widgets the engine uses are the same objects, intact.
    assert window.train_log in window.log_section.findChildren(
        type(window.train_log)
    )
    assert window.sleep_cycles in window.sleep_section.findChildren(
        type(window.sleep_cycles)
    )


def test_six_sections_are_not_in_the_main_window_any_more(window):
    assert not hasattr(window, "session_scroll")
    for attr in SECTION_ATTRS:
        section = getattr(window, attr)
        assert section.window() is window.run_details_window
        assert section not in window.bento_widget.findChildren(
            type(section)
        )
    # The bento page keeps only the core flow surfaces.
    assert window.bento_widget.isAncestorOf(window.go_btn)
    assert window.bento_widget.isAncestorOf(window.job_card)
    assert window.bento_widget.isAncestorOf(window.loss_curve)


def test_run_details_close_hides_never_destroys(window, qapp):
    win = window.open_run_details_window()
    qapp.processEvents()
    win.close()
    qapp.processEvents()
    assert win.isVisible() is False
    # Still the same live window, sections intact.
    assert window.run_details_window is win
    assert window.dataset_section.window() is win
    assert window.open_run_details_window() is win


def test_main_window_close_closes_run_details_cleanly(window, qapp):
    win = window.open_run_details_window()
    qapp.processEvents()
    assert win.isVisible()
    window.close()
    qapp.processEvents()
    assert window.isVisible() is False
    assert win.isVisible() is False


# -- job-pick behaviour ----------------------------------------------------


def test_picking_a_job_expands_its_section_without_opening_run_details(
    window, qapp
):
    window.set_session("lfm3-tool", "tool-calls")
    window._checklist_dismiss()
    assert window.run_details_window.isVisible() is False
    window.sleep_section.set_expanded(False)
    window.job_buttons["sleep"].click()
    qapp.processEvents()
    assert window.sleep_section.is_expanded() is True
    # The window did NOT pop open; the expansion waits inside it.
    assert window.run_details_window.isVisible() is False
    window.dataset_section.set_expanded(False)
    window.job_buttons["train"].click()
    qapp.processEvents()
    assert window.dataset_section.is_expanded() is True
    assert window.run_details_window.isVisible() is False


def test_picking_a_job_scrolls_when_run_details_is_open(window, qapp):
    window.set_session("lfm3-tool", "tool-calls")
    window._checklist_dismiss()
    window.open_run_details_window()
    window.run_details_window.resize(760, 500)
    qapp.processEvents()
    window.sleep_section.set_expanded(False)
    window.job_buttons["sleep"].click()
    qapp.processEvents()
    assert window.sleep_section.is_expanded() is True
    viewport = window.run_details_window.scroll.viewport()
    top = window.sleep_section.mapTo(
        viewport, window.sleep_section.rect().topLeft()
    )
    assert viewport.rect().adjusted(0, 0, 0, 60).contains(top)
    window.run_details_window.close()


# -- the main window fits ---------------------------------------------------


def test_bento_fits_1366x768_without_scrolling(window, qapp):
    from PySide6.QtCore import QPoint

    window.resize(1366, 768)
    window.show()
    qapp.processEvents()
    window.set_session("lfm3-tool", "tool-calls")
    window.check_dismiss_btn.click()
    qapp.processEvents()
    assert window.bento_widget.isVisible()
    # Every core surface sits inside the window: no scroll
    # area is needed to reach any of them.
    for widget in (
        window.go_btn, window.train_pause_btn,
        window.train_resume_btn, window.train_proof_btn,
        window.train_estimate_btn, window.train_progress,
    ):
        assert widget.isVisibleTo(window), widget
        top = widget.mapTo(window, QPoint(0, 0)).y()
        assert 0 <= top
        assert top + widget.height() <= window.height(), widget


# -- satellite windows still open by their AFTER routes --------------------


def _reject_modal(qapp, trigger):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    def close_dialog():
        dlg = QApplication.activeModalWidget()
        assert dlg is not None
        dlg.reject()

    QTimer.singleShot(100, close_dialog)
    trigger()
    qapp.processEvents()


def test_satellite_new_profile_via_door(window, qapp):
    _reject_modal(qapp, window._menu_action_new_profile.trigger)
    assert window._profile_dialog is not None


def test_satellite_new_project_via_door(window, qapp):
    window.set_session("lfm3-tool", None)
    qapp.processEvents()
    _reject_modal(qapp, window._menu_action_new_project.trigger)


def test_satellite_profile_and_project_details_via_door(window, qapp):
    window.set_session("lfm3-tool", "tool-calls")
    qapp.processEvents()
    window._menu_action_profiles.trigger()
    qapp.processEvents()
    profile_win = window._profile_windows["lfm3-tool"]
    assert profile_win.isVisible()
    profile_win.close()
    window._menu_action_projects.trigger()
    qapp.processEvents()
    project_win = window._project_windows[("lfm3-tool", "tool-calls")]
    assert project_win.isVisible()
    project_win.close()


def test_satellite_settings_howto_chat_trash_via_door(window, qapp):
    window._menu_action_settings.trigger()
    qapp.processEvents()
    assert window._settings_window.isVisible()
    window._settings_window.close()
    window._menu_action_howto.trigger()
    qapp.processEvents()
    assert window._howto_window.isVisible()
    window._howto_window.close()
    window._menu_action_chat.trigger()
    qapp.processEvents()
    assert window._chat_window.isVisible()
    window._chat_window.close()
    window._menu_action_trash.trigger()
    qapp.processEvents()
    from PySide6.QtWidgets import QDialog

    trash = [
        w for w in window.findChildren(QDialog)
        if w.windowTitle() == "Trash" and w.isVisible()
    ]
    assert trash
    trash[0].close()


def test_satellite_dialogs_still_open(window, qapp, seed_models):
    # The dialogs whose routes did not move (map items 45-48):
    # they still construct and open exactly as before.
    from stella.gui import (
        BridgePickDialog,
        DistillDialog,
        ImportPreviewDialog,
        ProbeResultsDialog,
    )
    from test_gui import _preview_summary, _probe_result

    seed_models(["lfm3:1.7b", "qwen3.5:4b"])
    distill = DistillDialog(window)
    distill.show()
    qapp.processEvents()
    assert distill.isVisible()
    distill.close()

    bridge = BridgePickDialog(
        [{"repo": "some/repo", "source": "bridge"}], parent=window
    )
    bridge.show()
    qapp.processEvents()
    assert bridge.isVisible()
    bridge.close()

    probe = ProbeResultsDialog(window, _probe_result())
    probe.show()
    qapp.processEvents()
    assert probe.isVisible()
    probe.close()

    preview = ImportPreviewDialog(window, _preview_summary())
    preview.show()
    qapp.processEvents()
    assert preview.isVisible()
    preview.close()


def test_probe_results_reachable_from_run_details(window):
    # "View probe results" (map item 47's button) now lives in
    # the Run details window, inside the Checkpoints section.
    assert window.checkpoints_section.isAncestorOf(
        window.train_view_probe_btn
    )
    assert window.train_view_probe_btn.window() is (
        window.run_details_window
    )
