"""Main NightyGo application window."""

import logging
import shlex
import subprocess
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtQuickWidgets import QQuickWidget

from nightygo.ai_profile import AiProfile
from nightygo.audio import StoneCaptureSound, StonePlacementSound
from nightygo.engine import AnalysisMove, AnalysisRoot, EngineConfig, GtpEngine
from nightygo.game_controller import GameController
from nightygo.i18n import LANGUAGES, retranslate_widget_tree, system_language, translate
from nightygo.library import GameLibrary
from nightygo.materials import STONE_MATERIALS
from nightygo.model import BLACK, WHITE, ReplayPosition
from nightygo.model_center import (
    ModelCenterDialog,
    apply_config_argument,
    apply_model_argument,
    automatic_search_options,
    ensure_gtp_config,
    prepare_gtp_engine,
)
from nightygo.preview import stone_pixmap
from nightygo.scoring import RuleEstimator, board_markers
from nightygo.review import GameReview
from nightygo.review_cache import ReviewCache
from nightygo.sgf import SgfError, read_sgf
from nightygo.share import draft_url
from nightygo.ui.analysis_graph import AnalysisGraph
from nightygo.ui.board_widget import BoardWidget
from nightygo.ui.candidate_hint import CandidateHint, loss_label
from nightygo.ui.dock_title_bar import DockTitleBar
from nightygo.ui.game_tree_view import GameTreeView
from nightygo.ui.theme import apply_application_theme
from nightygo.variation import VariationPreview

logger = logging.getLogger(__name__)


class MainWindow(QtWidgets.QMainWindow):
    """Coordinate the Go model and board view."""

    def __init__(self) -> None:
        super().__init__()
        self._settings = QtCore.QSettings("NightyGo", "NightyGo")
        self._language = str(self._settings.value("language", system_language()))
        if self._language not in LANGUAGES:
            self._language = "en"
        self._library = GameLibrary(self._settings)
        self._font_size = int(self._settings.value("font_size", 14))
        self._ui_theme = str(self._settings.value("ui_theme", "Dark"))
        self._motion_level = str(self._settings.value("motion_level", ""))
        if self._motion_level not in ("off", "subtle", "full"):
            self._motion_level = (
                "full"
                if self._settings.value("animations_enabled", True, type=bool)
                else "off"
            )
        self._apply_theme(self._ui_theme)
        self._set_font_size(self._font_size)
        self._controller = GameController(self)
        preferred = str(self._settings.value("board_size", 19))
        if preferred in ("9", "13"):
            self._controller.new_game(int(preferred))
        self._controller.stateChanged.connect(self._refresh)
        self._controller.errorOccurred.connect(
            lambda message: self.statusBar().showMessage(message, 5000)
        )
        self._engine = GtpEngine(self)
        self._loaded_engine_key = None
        self._engine.statusChanged.connect(self._engine_status_changed)
        self._engine.ready.connect(self._engine_ready)
        self._engine.errorOccurred.connect(
            lambda message: self.statusBar().showMessage(message, 7000)
        )
        self._engine.positionFailed.connect(self._position_sync_failed)
        self._engine.outputReceived.connect(self._engine_output_received)
        self._engine.candidatesUpdated.connect(self._analysis_updated)
        self._engine.rootInfoUpdated.connect(self._root_info_updated)
        self._engine.ownershipUpdated.connect(self._ownership_updated)
        self._engine.responseReceived.connect(self._engine_response_received)
        self._engine.responseReceived.connect(self._ai_move_finished)
        self._move_target = None
        self._move_command = None
        self._move_resume = False
        self._move_cancelled = False
        self._move_deadline = QtCore.QTimer(self)
        self._move_deadline.setSingleShot(True)
        self._move_deadline.timeout.connect(self._move_timed_out)
        self.game = self._controller.game
        self._stone_sound = StonePlacementSound(self)
        self._capture_sound = StoneCaptureSound(self)
        self._discard_on_close = False
        self._engine_shutdown_waiting = False
        self._board = BoardWidget(self)
        self._board.set_ui_theme(self._ui_theme)
        self._board.set_board_material(self._settings.value("board_material", "Night sky"))
        self._board.set_stone_material(self._settings.value("stone_material", "Moonstone"))
        self._board.set_material_strength(int(self._settings.value("material_strength", 100)))
        self._board.set_performance_overlay(self._settings.value("show_performance", False, type=bool))
        self._board.set_motion_level(self._motion_level)
        self._board.set_game(self.game)
        self._board.point_clicked.connect(self._play_at)

        self._undo_button = QtWidgets.QPushButton("Undo")
        self._undo_button.clicked.connect(self._undo)
        self._redo_button = QtWidgets.QPushButton("Redo")
        self._redo_button.clicked.connect(self._redo)
        self._previous_button = QtWidgets.QPushButton("Previous")
        self._previous_button.clicked.connect(self._previous)
        self._next_button = QtWidgets.QPushButton("Next")
        self._next_button.setProperty("variant", "primary")
        self._next_button.clicked.connect(self._next)
        self._variations = QtWidgets.QComboBox()
        self._variations.setMinimumWidth(120)
        self._variations.currentIndexChanged.connect(self._refresh_navigation)
        pass_button = QtWidgets.QPushButton("Pass")
        pass_button.setProperty("variant", "secondary")
        pass_button.clicked.connect(self._pass_turn)
        self._capture_label = QtWidgets.QLabel()
        saved_sound = self._settings.value(
            "placement_sound", StonePlacementSound.available_sounds()[0]
        )
        if saved_sound not in StonePlacementSound.available_sounds():
            logger.info("Replacing unavailable saved placement sound %r", saved_sound)
            saved_sound = StonePlacementSound.available_sounds()[0]
            self._settings.setValue("placement_sound", saved_sound)
        self._stone_sound.set_sound(saved_sound)

        self._game_tree = GameTreeView(self)
        self._game_tree.node_selected.connect(self._tree_node_selected)
        self._tree_dock = QtWidgets.QDockWidget("Game Tree", self)
        self._tree_dock.setObjectName("gameTreeDock")
        self._collection_selector = QtWidgets.QComboBox()
        self._collection_selector.activated.connect(self._select_collection_game)
        tree_panel = QtWidgets.QWidget()
        tree_layout = QtWidgets.QVBoxLayout(tree_panel)
        tree_layout.setContentsMargins(0, 0, 0, 0)
        tree_layout.addWidget(self._collection_selector)
        tree_actions = QtWidgets.QHBoxLayout()
        main_only = QtWidgets.QPushButton("Main line only")
        main_only.setCheckable(True)
        main_only.toggled.connect(self._game_tree.set_main_only)
        fit_tree = QtWidgets.QPushButton("Fit tree")
        fit_tree.clicked.connect(self._game_tree.fit_tree)
        tree_actions.addWidget(main_only)
        tree_actions.addWidget(fit_tree)
        tree_layout.addLayout(tree_actions)
        self._tree_counts = QtWidgets.QLabel()
        self._tree_counts.setWordWrap(True)
        tree_layout.addWidget(self._tree_counts)
        tree_layout.addWidget(self._game_tree, 1)
        self._tree_dock.setWidget(tree_panel)
        self._displayed_root = self._controller.root
        self._tree_dock.setTitleBarWidget(DockTitleBar(self._tree_dock))
        self._game_tree.set_stone_material(
            self._settings.value("stone_material", "Moonstone")
        )
        self._game_tree.set_motion_level(self._motion_level)

        self._engine_progress = QtWidgets.QProgressBar()
        self._engine_progress.setRange(0, 0)
        self._engine_progress.setTextVisible(False)
        self._engine_progress.setFixedHeight(14)
        self._engine_progress.hide()
        self._profile_summary = QtWidgets.QLabel()
        self._profile_summary.setWordWrap(True)
        self._profile_summary.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self._analysis_status = QtWidgets.QLabel(self._t("Open AI Studio and set up a model first"))
        self._analysis_summary = QtWidgets.QLabel("No analysis available")
        self._analysis_summary.setWordWrap(True)
        self._candidate_list = QtWidgets.QListWidget()
        self._candidate_list.setIconSize(QtCore.QSize(22, 22))
        self._candidate_list.setWordWrap(True)
        self._candidate_list.setMinimumHeight(215)
        self._candidate_list.hide()
        self._candidate_list.setVerticalScrollMode(QtWidgets.QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._candidate_list.itemActivated.connect(
            lambda item: self._preview_candidate(item.data(QtCore.Qt.ItemDataRole.UserRole))
        )
        self._candidate_icons: dict[tuple, QtGui.QIcon] = {}
        self._pv_callout = ""
        self._candidate_list.setToolTip(self._t("Candidate colors show expected point loss. The cyan ring marks the engine’s top move."))
        self._candidate_list.itemClicked.connect(lambda item: self._preview_candidate(item.data(QtCore.Qt.ItemDataRole.UserRole)))
        self._board.candidateClicked.connect(self._preview_candidate)
        self._pv: VariationPreview | None = None
        self._pv_vertex = ""
        self._pv_panel = QtWidgets.QWidget()
        pv_column = QtWidgets.QVBoxLayout(self._pv_panel)
        pv_column.setContentsMargins(0, 0, 0, 0)
        self._pv_status = QtWidgets.QLabel()
        self._pv_status.setWordWrap(True)
        pv_column.addWidget(self._pv_status)
        pv_controls = QtWidgets.QHBoxLayout()
        self._pv_previous = QtWidgets.QPushButton("‹")
        self._pv_next = QtWidgets.QPushButton("›")
        for button, label in ((self._pv_previous, "Previous"), (self._pv_next, "Next")):
            button.setToolTip(label)
            button.setAccessibleName(label)
        self._pv_previous.clicked.connect(lambda: self._step_preview(-1))
        self._pv_next.clicked.connect(lambda: self._step_preview(1))
        close_pv = QtWidgets.QPushButton("Close preview")
        close_pv.clicked.connect(self._close_preview)
        for button in (self._pv_previous, self._pv_next, close_pv):
            pv_controls.addWidget(button)
        pv_column.addLayout(pv_controls)
        self._pv_panel.hide()
        self._analysis_data: dict[str, AnalysisMove] = {}
        self._last_root_metrics: tuple[float, float | None, int] | None = None
        self._analysis_requested = False
        self._analysis_restart_pending = False
        self._analysis_position = None
        self._review: GameReview | None = None
        self._review_cache: ReviewCache | None = None
        self._review_stones_command: int | None = None
        self._review_winrate: float | None = None
        self._review_resume_analysis = False
        self._reviewing = False
        self._review_requested = False
        self._review_search_command: int | None = None
        self._review_cancelling = False
        self._show_ownership = QtWidgets.QCheckBox("Ownership overlay")
        self._show_ownership.toggled.connect(lambda shown: self._board.set_ownership(
            self._latest_ownership if shown and not self._pv else (), self.game.size if shown else 0
        ))
        self._latest_ownership: tuple[float, ...] = ()
        self._analysis_graph = AnalysisGraph(self)
        self._analysis_graph.move_selected.connect(self._jump_to_review_move)
        self._review_rate = QtWidgets.QLabel(self)
        self._review_rate.setWordWrap(True)
        self._review_slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal, self)
        self._review_slider.valueChanged.connect(self._jump_to_review_move)
        self._review_button = QtWidgets.QPushButton("Review full game")
        self._review_button.clicked.connect(self._start_game_review)
        self._review_stop_button = QtWidgets.QPushButton("Stop review")
        self._review_stop_button.clicked.connect(self._stop_game_review)
        self._review_stop_button.setEnabled(False)
        self._review_findings = QtWidgets.QListWidget(self)
        self._review_findings.setWordWrap(True)
        self._review_findings.itemClicked.connect(self._jump_to_review_move)
        self._start_analysis_button = QtWidgets.QPushButton("Analyze position")
        self._start_analysis_button.clicked.connect(self._start_analysis_button_clicked)
        self._start_analysis_button.setProperty("variant", "primary")
        self._ai_move_button = QtWidgets.QPushButton("AI move")
        self._ai_move_button.clicked.connect(self._play_ai_move)
        stop_analysis_button = QtWidgets.QPushButton("Stop")
        stop_analysis_button.clicked.connect(self._stop_engine_analysis)
        configure_engine_button = QtWidgets.QPushButton("AI Studio…")
        configure_engine_button.setProperty("variant", "secondary")
        configure_engine_button.clicked.connect(self._open_model_center)
        play_candidate_button = QtWidgets.QPushButton("Play selected move")
        play_candidate_button.clicked.connect(self._play_selected_candidate)
        analysis_buttons = QtWidgets.QHBoxLayout()
        analysis_buttons.addWidget(self._start_analysis_button)
        analysis_buttons.addWidget(stop_analysis_button)
        analysis_layout = QtWidgets.QVBoxLayout()
        analysis_layout.addWidget(self._profile_summary)
        analysis_layout.addWidget(self._analysis_status)
        analysis_layout.addWidget(self._engine_progress)
        analysis_layout.addLayout(analysis_buttons)
        configure_row = QtWidgets.QHBoxLayout()
        configure_row.addWidget(configure_engine_button)
        configure_row.addWidget(self._ai_move_button)
        analysis_layout.addLayout(configure_row)
        analysis_layout.addWidget(self._analysis_summary)
        analysis_layout.addWidget(self._analysis_graph)
        analysis_layout.addWidget(self._review_rate)
        analysis_layout.addWidget(self._review_slider)
        analysis_layout.addWidget(self._show_ownership)
        analysis_layout.addWidget(self._candidate_list, 1)
        analysis_layout.addWidget(self._pv_panel)
        analysis_layout.addWidget(play_candidate_button)
        review_buttons = QtWidgets.QHBoxLayout()
        review_buttons.addWidget(self._review_button)
        review_buttons.addWidget(self._review_stop_button)
        analysis_layout.addLayout(review_buttons)
        analysis_layout.addWidget(self._review_findings)
        analysis_widget = QtWidgets.QWidget(self)
        analysis_widget.setLayout(analysis_layout)
        self._analysis_dock = QtWidgets.QDockWidget("AI Analysis", self)
        self._analysis_dock.setObjectName("analysisDock")
        self._analysis_status.setWordWrap(True)
        self._analysis_scroll = QtWidgets.QScrollArea(self)
        self._analysis_scroll.setWidgetResizable(True)
        self._analysis_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self._analysis_scroll.setWidget(analysis_widget)
        self._analysis_scroll.setMinimumWidth(290)
        self._analysis_dock.setWidget(self._analysis_scroll)
        self._analysis_dock.setTitleBarWidget(DockTitleBar(self._analysis_dock))

        self._comment_editor = QtWidgets.QPlainTextEdit(self)
        self._comment_editor.setPlaceholderText("Comments for the selected move…")
        save_comment_button = QtWidgets.QPushButton("Save comment")
        save_comment_button.clicked.connect(self._save_current_comment)
        comment_layout = QtWidgets.QVBoxLayout()
        comment_layout.addWidget(self._comment_editor, 1)
        comment_layout.addWidget(save_comment_button)
        comment_widget = QtWidgets.QWidget(self)
        comment_widget.setLayout(comment_layout)
        self._comments_dock = QtWidgets.QDockWidget("Comments", self)
        self._comments_dock.setObjectName("commentsDock")
        self._comments_dock.setWidget(comment_widget)
        self._comments_dock.setTitleBarWidget(DockTitleBar(self._comments_dock))

        self._library_search = QtWidgets.QLineEdit(self)
        self._library_search.setPlaceholderText("Search players, event, result, or tags")
        self._library_search.textChanged.connect(self._refresh_library)
        self._library_list = QtWidgets.QListWidget(self)
        self._library_list.itemDoubleClicked.connect(self._open_library_item)
        self._library_empty = QtWidgets.QLabel(self._t("No saved games yet"), self)
        self._library_empty.setObjectName("emptyState")
        self._library_empty.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self._library_stack = QtWidgets.QStackedWidget(self)
        self._library_stack.addWidget(self._library_empty)
        self._library_stack.addWidget(self._library_list)
        tag_button = QtWidgets.QPushButton("Edit tags…", self)
        tag_button.clicked.connect(self._edit_library_tags)
        library_layout = QtWidgets.QVBoxLayout()
        library_layout.addWidget(self._library_search)
        library_layout.addWidget(self._library_stack, 1)
        library_buttons = QtWidgets.QHBoxLayout()
        archive = QtWidgets.QPushButton("Save to library")
        archive.clicked.connect(self._archive_game)
        forget = QtWidgets.QPushButton("Remove from list")
        forget.clicked.connect(self._forget_game)
        library_buttons.addWidget(tag_button)
        library_buttons.addWidget(forget)
        library_layout.addLayout(library_buttons)
        library_layout.addWidget(archive)
        library_widget = QtWidgets.QWidget(self)
        library_widget.setLayout(library_layout)
        self._library_dock = QtWidgets.QDockWidget("Game Library", self)
        self._library_dock.setObjectName("libraryDock")
        self._library_dock.setWidget(library_widget)
        self._library_dock.setTitleBarWidget(DockTitleBar(self._library_dock))

        undo_action = QtGui.QAction("Undo", self)
        undo_action.setShortcut(QtGui.QKeySequence.StandardKey.Undo)
        undo_action.triggered.connect(self._undo)
        self.addAction(undo_action)
        redo_action = QtGui.QAction("Redo", self)
        redo_action.setShortcut(QtGui.QKeySequence.StandardKey.Redo)
        redo_action.triggered.connect(self._redo)
        self.addAction(redo_action)
        self._create_file_menu()
        self._create_edit_menu()
        header_toolbar = self.addToolBar("NightyGo")
        header_toolbar.setObjectName("mainHeaderToolbar")
        header_toolbar.setMovable(False)
        self._brand_label = QtWidgets.QLabel("NIGHTYGO", self)
        self._brand_label.setObjectName("brandMark")
        self._brand_caption = QtWidgets.QLabel(self._t("Go · Study Studio"), self)
        self._brand_caption.setObjectName("brandCaption")
        header_toolbar.addWidget(self._brand_label)
        header_toolbar.addWidget(self._brand_caption)
        header_toolbar.addSeparator()
        header_spacer = QtWidgets.QWidget(self)
        header_spacer.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        header_toolbar.addWidget(header_spacer)
        self._toolbar_status = QtWidgets.QLabel(self)
        self._toolbar_status.setObjectName("toolbarStatus")
        header_toolbar.addWidget(self._toolbar_status)
        header_toolbar.addSeparator()
        self._language_button = QtWidgets.QToolButton(self)
        self._language_button.setObjectName("languageButton")
        self._language_button.setProperty("variant", "quiet")
        self._language_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self._language_menu = QtWidgets.QMenu(self._language_button)
        self._language_actions: dict[str, QtGui.QAction] = {}
        language_group = QtGui.QActionGroup(self)
        language_group.setExclusive(True)
        for code, label in LANGUAGES.items():
            action = self._language_menu.addAction(label)
            action.setCheckable(True)
            action.setData(code)
            action.setChecked(code == self._language)
            action.triggered.connect(lambda _checked=False, selected=code: self._set_language(selected))
            language_group.addAction(action)
            self._language_actions[code] = action
        self._language_button.setMenu(self._language_menu)
        header_toolbar.addWidget(self._language_button)
        controls = QtWidgets.QHBoxLayout()
        self._first_button = QtWidgets.QToolButton()
        self._last_button = QtWidgets.QToolButton()
        for button, icon, label, callback in (
            (self._first_button, "SP_MediaSkipBackward", "First position", self._controller.first),
            (self._last_button, "SP_MediaSkipForward", "Last position", self._controller.last),
        ):
            button.setIcon(self.style().standardIcon(getattr(QtWidgets.QStyle.StandardPixmap, icon)))
            button.setToolTip(label)
            button.setAccessibleName(label)
            button.setMinimumSize(36, 36)
            button.clicked.connect(callback)
        controls.addWidget(self._first_button)
        controls.addWidget(self._previous_button)
        controls.addWidget(self._next_button)
        controls.addWidget(self._last_button)
        controls.addWidget(self._variations)
        controls.addStretch(1)
        controls.addWidget(self._undo_button)
        controls.addWidget(self._redo_button)
        controls.addWidget(pass_button)
        controls_widget = QtWidgets.QWidget(self)
        controls_widget.setObjectName("controlsSurface")
        controls_column = QtWidgets.QVBoxLayout(controls_widget)
        controls_column.setContentsMargins(14, 8, 14, 8)
        controls_column.addLayout(controls)
        estimate_row = QtWidgets.QHBoxLayout()
        self._territory_toggle = QtWidgets.QCheckBox("Rule territory")
        self._life_toggle = QtWidgets.QCheckBox("Life and death")
        estimate_row.addWidget(self._territory_toggle)
        estimate_row.addWidget(self._life_toggle)
        estimate_row.addStretch(1)
        estimate_row.addWidget(self._capture_label)
        controls_column.addLayout(estimate_row)
        self._score_summary = QtWidgets.QLabel()
        self._score_summary.setWordWrap(True)
        controls_column.addWidget(self._score_summary)
        self._estimator = None
        self._score_key = None
        self._score_result = None
        self._territory_toggle.toggled.connect(self._refresh_estimate)
        self._life_toggle.toggled.connect(self._refresh_estimate)
        controls.setSpacing(8)
        controls_column.setSizeConstraint(QtWidgets.QLayout.SizeConstraint.SetMinimumSize)
        controls_widget.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Expanding,
        )
        self._controls_dock = QtWidgets.QDockWidget("Controls", self)
        self._controls_dock.setObjectName("controlsDock")
        self._controls_dock.setWidget(controls_widget)
        self._controls_dock.setTitleBarWidget(DockTitleBar(self._controls_dock))

        self._workspace_stack = QtWidgets.QStackedWidget(self)
        self._workspace_stack.addWidget(self._board)
        self._qml_workspace = QQuickWidget(self)
        self._qml_workspace.rootContext().setContextProperty("gameController", self._controller)
        self._qml_workspace.rootContext().setContextProperty("uiTheme", self._ui_theme)
        self._qml_workspace.rootContext().setContextProperty("uiLanguage", self._language)
        self._qml_workspace.rootContext().setContextProperty("uiFontSize", self._font_size)
        self._qml_workspace.rootContext().setContextProperty(
            "boardMaterialName", self._settings.value("board_material", "Night sky")
        )
        self._qml_workspace.rootContext().setContextProperty(
            "stoneMaterialName", self._settings.value("stone_material", "Moonstone")
        )
        self._qml_workspace.rootContext().setContextProperty("motionLevel", self._motion_level)
        self._qml_workspace.rootContext().setContextProperty(
            "materialStrength", int(self._settings.value("material_strength", 100)) / 100.0
        )
        self._qml_workspace.setResizeMode(QQuickWidget.ResizeMode.SizeRootObjectToView)
        self._qml_workspace.setSource(QtCore.QUrl.fromLocalFile(
            str(Path(__file__).resolve().parents[1] / "qml" / "BoardWorkspace.qml")
        ))
        if self._qml_workspace.rootObject() is not None:
            quick_board = self._qml_workspace.rootObject()
            self._board.bind_quick_board(self._qml_workspace)
            quick_board.candidateRequested.connect(self._preview_candidate)
            self._board.candidatesChanged.connect(lambda points: quick_board.setProperty("candidates", points))
        self._workspace_stack.addWidget(self._qml_workspace)
        central_widget = QtWidgets.QWidget(self)
        central_layout = QtWidgets.QVBoxLayout(central_widget)
        central_layout.setContentsMargins(0, 0, 0, 0)
        game_bar = QtWidgets.QHBoxLayout()
        game_bar.setContentsMargins(12, 0, 8, 0)
        self._game_details = QtWidgets.QLabel()
        self._game_details.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self._game_details.setWordWrap(True)
        self._game_details.setMinimumWidth(0)
        self._game_details.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        self._game_details.setMaximumHeight(90)
        game_bar.addWidget(self._game_details, 1)
        self._callout = QtWidgets.QLabel()
        self._callout.setObjectName("toolbarStatus")
        self._callout.hide()
        game_bar.addWidget(self._callout)
        edit_game = QtWidgets.QToolButton()
        edit_game.setText("✎")
        edit_game.setToolTip("Game information…")
        edit_game.setAccessibleName("Game information…")
        edit_game.setMinimumSize(36, 36)
        edit_game.clicked.connect(self._edit_game_info)
        game_bar.addWidget(edit_game)
        central_layout.addLayout(game_bar)
        central_layout.addWidget(self._workspace_stack, 1)
        self.setCentralWidget(central_widget)
        self.addDockWidget(QtCore.Qt.DockWidgetArea.RightDockWidgetArea, self._tree_dock)
        self.addDockWidget(QtCore.Qt.DockWidgetArea.RightDockWidgetArea, self._analysis_dock)
        self.tabifyDockWidget(self._tree_dock, self._analysis_dock)
        self._analysis_dock.raise_()
        self.resizeDocks([self._analysis_dock], [410], QtCore.Qt.Orientation.Horizontal)
        self.addDockWidget(QtCore.Qt.DockWidgetArea.BottomDockWidgetArea, self._controls_dock)
        view_menu = self.menuBar().addMenu("View")
        qml_action = view_menu.addAction("QML workspace preview")
        qml_action.setCheckable(True)
        qml_action.toggled.connect(lambda enabled: self._workspace_stack.setCurrentIndex(1 if enabled else 0))
        if self._qml_workspace.status() == QQuickWidget.Status.Error:
            errors = "; ".join(error.toString() for error in self._qml_workspace.errors())
            logger.error("QML workspace failed to load: %s", errors)
            qml_action.setEnabled(False)
            self.statusBar().showMessage("QML workspace failed to load; see application log", 8000)
        view_menu.addAction(self._tree_dock.toggleViewAction())
        view_menu.addAction(self._analysis_dock.toggleViewAction())
        view_menu.addAction(self._comments_dock.toggleViewAction())
        view_menu.addAction(self._library_dock.toggleViewAction())
        view_menu.addAction(self._controls_dock.toggleViewAction())
        view_menu.addSeparator()
        for label, preset in (("Play layout", "play"), ("Review layout", "review"), ("Study layout", "study")):
            action = view_menu.addAction(label)
            action.triggered.connect(lambda _checked=False, name=preset: self._apply_layout_preset(name))
        settings_menu = self.menuBar().addMenu("Settings")
        preferences_action = settings_menu.addAction("Preferences…")
        preferences_action.triggered.connect(self._open_settings)
        model_center_action = settings_menu.addAction("AI Studio…")
        model_center_action.triggered.connect(self._open_model_center)
        self.addDockWidget(QtCore.Qt.DockWidgetArea.RightDockWidgetArea, self._comments_dock)
        self.tabifyDockWidget(self._tree_dock, self._comments_dock)
        self._comments_dock.hide()
        self.addDockWidget(QtCore.Qt.DockWidgetArea.RightDockWidgetArea, self._library_dock)
        self.tabifyDockWidget(self._tree_dock, self._library_dock)
        self._library_dock.hide()
        self.setWindowTitle("NightyGo")
        self.resize(1180, 860)
        self.resizeDocks(
            [self._controls_dock],
            [100],
            QtCore.Qt.Orientation.Vertical,
        )
        self._set_font_size(self._font_size)
        self._board.markupRequested.connect(self._apply_markup)
        self._recovery_path = Path(QtCore.QStandardPaths.writableLocation(
            QtCore.QStandardPaths.StandardLocation.AppDataLocation
        )) / "recovery.sgf"
        self._recovery_timer = QtCore.QTimer(self)
        self._recovery_timer.setSingleShot(True)
        self._recovery_timer.setInterval(1200)
        self._recovery_timer.timeout.connect(self._write_recovery)
        self._controller.stateChanged.connect(self._schedule_recovery)
        self._initial_layout = self.saveState(1)
        reset_layout = view_menu.addAction("Reset panel layout")
        reset_layout.triggered.connect(lambda: self.restoreState(self._initial_layout, 1))
        saved_layout = self._settings.value("workspace/panels")
        if isinstance(saved_layout, QtCore.QByteArray):
            self.restoreState(saved_layout, 1)
        self._offer_recovery()
        self._refresh_library()
        self._refresh()
        self._retranslate_ui()

    def _t(self, source: str, **values) -> str:
        return translate(source, self._language, **values)

    def _set_language(self, language: str) -> None:
        if language not in LANGUAGES or language == self._language:
            return
        self._language = language
        self._settings.setValue("language", language)
        self._settings.sync()
        self._retranslate_ui()

    def _retranslate_ui(self) -> None:
        retranslate_widget_tree(self, self._language)
        for code, action in self._language_actions.items():
            action.setChecked(code == self._language)
        self._language_button.setText(self._t("Language"))
        self._language_button.setToolTip(self._t("Language"))
        self._brand_caption.setText(self._t("Go · Study Studio"))
        self._refresh_profile_summary()
        if self._pv:
            self._draw_preview()
        self._refresh_game_details()
        if self._library_list.count() == 0:
            self._library_empty.setText(
                self._t("No games match this search" if self._library_search.text().strip() else "No saved games yet")
            )
        for dock in (self._tree_dock, self._analysis_dock, self._comments_dock, self._library_dock, self._controls_dock):
            title_bar = dock.titleBarWidget()
            if isinstance(title_bar, DockTitleBar):
                title_bar.set_language(self._language)
        self._candidate_list.setToolTip(self._t("Candidate colors show expected point loss. The cyan ring marks the engine’s top move."))
        self._refresh_collection_selector()
        self._refresh_estimate()
        self._refresh_tree_counts()
        self._game_tree.set_language(self._language)
        self._game_tree.set_theme(self._ui_theme)
        self._analysis_graph.set_language(self._language)
        self._analysis_graph.set_theme(self._ui_theme)
        self._qml_workspace.rootContext().setContextProperty("uiLanguage", self._language)
        self.setWindowTitle("NightyGo" + (" *" if self._controller.isDirty else ""))
        self._capture_label.setText(
            self._t("Captured  Black: {black}   White: {white}", black=self.game.captures[BLACK], white=self.game.captures[WHITE])
        )
        if self.game.is_finished:
            self.statusBar().showMessage(self._t("Game ended after two passes"))
            self._toolbar_status.setText(self._t("Game ended after two passes"))
        else:
            color = self._t("Black" if self.game.to_play == BLACK else "White")
            self.statusBar().showMessage(self._t("{color} to play", color=color))
            self._toolbar_status.setText(self._t("{color} to play", color=color))
        if self._markup_actions.checkedAction().data():
            self._toolbar_status.setText(self._markup_actions.checkedAction().text())
        self._populate_variations(self._variations.currentIndex())
        if self._analysis_data:
            self._refresh_candidate_hints()
        if self._last_root_metrics is not None:
            self._set_root_summary(*self._last_root_metrics)
        else:
            self._analysis_summary.setText(self._t("Analysis not available for this move"))
        self._render_review()
        if self._review and not self._review_requested and not self._analysis_requested:
            self._analysis_status.setText(self._review_status())
        elif self._engine.status in (GtpEngine.STARTING, GtpEngine.STOPPED, GtpEngine.ANALYZING, GtpEngine.ERROR):
            self._engine_status_changed(self._engine.status)
        else:
            self._analysis_status.setText(self._t("Engine ready"))

    def _create_edit_menu(self) -> None:
        menu = self.menuBar().addMenu("Edit")
        game_info = menu.addAction("Game information…")
        game_info.triggered.connect(self._edit_game_info)
        comment = menu.addAction("Edit current comment")
        comment.triggered.connect(self._comments_dock.show)
        menu.addSeparator()
        self._promote_action = menu.addAction("Make current variation the main line")
        self._promote_action.triggered.connect(self._controller.make_current_variation_mainline)
        self._delete_action = menu.addAction("Delete current variation")
        self._delete_action.triggered.connect(self._confirm_delete_variation)
        self._tree_undo_action = menu.addAction("Undo tree edit")
        self._tree_undo_action.setShortcut("Ctrl+Alt+Z")
        self._tree_undo_action.triggered.connect(self._controller.undo_tree_edit)
        markup_menu = menu.addMenu("Add board markup")
        self._markup_actions = QtGui.QActionGroup(self)
        self._markup_actions.setExclusive(True)
        self._pending_line_start = None
        self._markup_node = self._controller.current_node
        tools = (
            ("Play stones", ""),
            ("Triangle", "triangle"),
            ("Square", "square"),
            ("Circle", "circle"),
            ("Cross mark", "cross"),
            ("Text label…", "label"),
            ("Line", "line"),
            ("Arrow", "arrow"),
        )
        for label, mode in tools:
            action = markup_menu.addAction(label)
            action.setCheckable(True)
            action.setData(mode)
            self._markup_actions.addAction(action)
            action.setChecked(not mode)
            action.triggered.connect(
                lambda _checked=False, selected=mode: self._select_markup_tool(selected)
            )

    def _confirm_delete_variation(self) -> None:
        count = 0
        pending = [self._controller.current_node]
        while pending:
            count += 1
            pending.extend(pending.pop().children)
        answer = QtWidgets.QMessageBox.question(
            self, self._t("Delete current variation"),
            self._t("Delete this branch ({count} nodes)?", count=count),
            defaultButton=QtWidgets.QMessageBox.StandardButton.No,
        )
        if answer == QtWidgets.QMessageBox.StandardButton.Yes:
            self._controller.delete_current_variation()

    def _create_file_menu(self) -> None:
        menu = self.menuBar().addMenu("File")
        new_action = menu.addAction("New Game")
        new_action.setShortcut(QtGui.QKeySequence.StandardKey.New)
        new_action.triggered.connect(self._new_game)
        open_action = menu.addAction("Open SGF…")
        open_action.setShortcut(QtGui.QKeySequence.StandardKey.Open)
        open_action.triggered.connect(self._open_sgf)
        save_action = menu.addAction("Save SGF")
        save_action.setShortcut(QtGui.QKeySequence.StandardKey.Save)
        save_action.triggered.connect(self._save_sgf)
        save_as_action = menu.addAction("Save SGF As…")
        save_as_action.setShortcut(QtGui.QKeySequence.StandardKey.SaveAs)
        save_as_action.triggered.connect(self._save_sgf_as)
        menu.addAction("Save to library").triggered.connect(self._archive_game)
        menu.addAction("Send mail…").triggered.connect(self._draft_mail)

    def _draft_mail(self) -> None:
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle(self._t("Send mail…"))
        layout = QtWidgets.QVBoxLayout(dialog)
        note = QtWidgets.QLabel(self._t(
            "Your email address stays on this device until you clear it. Review the SGF in your mail app before sending."
        ))
        note.setWordWrap(True)
        layout.addWidget(note)
        address = QtWidgets.QLineEdit(str(self._settings.value("mail/address", "")))
        address.setPlaceholderText(self._t("Email address"))
        address.setAccessibleName(self._t("Email address"))
        layout.addWidget(address)
        warning = QtWidgets.QLabel()
        warning.setWordWrap(True)
        layout.addWidget(warning)
        buttons = QtWidgets.QDialogButtonBox()
        forget = buttons.addButton(self._t("Forget address"), QtWidgets.QDialogButtonBox.ButtonRole.ResetRole)
        forget.clicked.connect(address.clear)
        forget.clicked.connect(lambda: self._settings.remove("mail/address"))
        buttons.addButton(self._t("Cancel"), QtWidgets.QDialogButtonBox.ButtonRole.RejectRole)
        submit = buttons.addButton(self._t("Open draft"), QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        submit.setDefault(True)
        layout.addWidget(buttons)

        def compose() -> None:
            try:
                url = draft_url(address.text(), self._controller.collection, self._t("NightyGo game record"))
            except ValueError as error:
                warning.setText(self._t(str(error)))
                return
            self._settings.setValue("mail/address", address.text().strip())
            if QtGui.QDesktopServices.openUrl(url):
                dialog.accept()
            else:
                warning.setText(self._t("No email app opened. Export the SGF instead."))

        buttons.accepted.connect(compose)
        buttons.rejected.connect(dialog.reject)
        dialog.resize(510, 240)
        dialog.exec()
        dialog.deleteLater()

    def _play_at(self, x: int, y: int) -> None:
        if self._controller.play_at(x, y):
            self._play_move_sounds()

    def _play_move_sounds(self) -> None:
        if self._stone_sound.selected_sound == "Off":
            return
        move = self.game.last_move
        count = len(move.captured) + len(move.self_captured) if move is not None else 0
        if count and self._stone_sound.uses_cat_voice:
            self._capture_sound.play(count, cat_voice=True)
            return
        self._stone_sound.play()
        if count:
            QtCore.QTimer.singleShot(
                90, self, lambda: self._stone_sound.selected_sound != "Off" and self._capture_sound.play(count)
            )

    def _undo(self) -> None:
        self._controller.undo()

    def _redo(self) -> None:
        self._controller.redo()

    def _pass_turn(self) -> None:
        self._controller.pass_turn()

    def _previous(self) -> None:
        self._controller.previous()

    def _next(self) -> None:
        self._controller.next(self._variations.currentIndex())

    def _new_game(self) -> None:
        if not self._confirm_discard_changes():
            return
        sizes = ("9", "13", "19")
        preferred_size = str(self._settings.value("board_size", 19))
        if preferred_size not in sizes:
            preferred_size = "19"
        selected, accepted = QtWidgets.QInputDialog.getItem(
            self,
            self._t("New Game"),
            self._t("Board size"),
            sizes,
            sizes.index(preferred_size),
            False,
        )
        if not accepted:
            return
        board_size = int(selected)
        self._settings.setValue("board_size", board_size)
        self._controller.new_game(board_size)

    def _open_sgf(self) -> None:
        if not self._confirm_discard_changes():
            return
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, self._t("Open SGF…"), "", self._t("SGF files (*.sgf *.SGF);;All files (*)")
        )
        if not path:
            return
        if self._controller.load_sgf(path):
            self._library.touch(path)
            self._refresh_library()
            if len(self._controller.collection.games) > 1:
                self._tree_dock.show()
                self._tree_dock.raise_()

    def _save_sgf(self) -> None:
        if (not self._controller.current_path
                or Path(self._controller.current_path).parent == self._library.archive_folder):
            self._save_sgf_as()
            return
        self._write_to(self._controller.current_path)

    def _save_sgf_as(self) -> None:
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            self._t("Save SGF"),
            "game.sgf" if Path(self._controller.current_path).parent == self._library.archive_folder
            else self._controller.current_path or "game.sgf",
            self._t("SGF files (*.sgf)"),
        )
        if not path:
            return
        if Path(path).suffix.lower() != ".sgf":
            path += ".sgf"
        self._write_to(path)

    def _write_to(self, path: str) -> None:
        if self._controller.save_sgf(path):
            self._library.touch(path)
            self._refresh_library()
            self._remove_recovery()
            self.statusBar().showMessage(self._t("Saved {path}", path=path), 3000)

    def _confirm_discard_changes(self) -> bool:
        if not self._controller.isDirty:
            return True
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle(self._t("Unsaved game"))
        box.setText(self._t("This game has unsaved changes."))
        box.setInformativeText(self._t("Save the changes before continuing?"))
        save = box.addButton(self._t("Save"), QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        archive = box.addButton(self._t("Save to library"), QtWidgets.QMessageBox.ButtonRole.ActionRole)
        discard = box.addButton(self._t("Discard"), QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(self._t("Cancel"), QtWidgets.QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save)
        box.exec()
        if box.clickedButton() is save:
            self._save_sgf()
            return not self._controller.isDirty
        if box.clickedButton() is archive:
            return self._archive_game()
        return box.clickedButton() is discard

    def _offer_recovery(self) -> None:
        if not self._recovery_path.is_file():
            return
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle(self._t("Recover unsaved game?"))
        box.setText(self._t("A recent autosaved game was found. Restore it?"))
        restore = box.addButton(self._t("Restore"), QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        box.addButton(self._t("Discard"), QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(restore)
        box.exec()
        if box.clickedButton() is restore:
            self._controller.load_recovery(self._recovery_path)
            self.statusBar().showMessage(self._t("Recovered autosaved game; save it to keep the changes"), 6000)
        else:
            self._remove_recovery()

    def _schedule_recovery(self) -> None:
        if self._controller.isDirty:
            self._recovery_timer.start()
        else:
            self._recovery_timer.stop()
            self._remove_recovery()

    def _write_recovery(self) -> None:
        if not self._controller.isDirty:
            return
        try:
            self._recovery_path.parent.mkdir(parents=True, exist_ok=True)
            self._controller.save_recovery(self._recovery_path)
        except OSError:
            logger.exception("Could not write game recovery snapshot")

    def _remove_recovery(self) -> None:
        try:
            self._recovery_path.unlink(missing_ok=True)
        except OSError:
            logger.warning("Could not remove recovery snapshot %s", self._recovery_path)

    def _archive_game(self) -> bool:
        try:
            self._library.archive(self._controller.collection)
        except OSError as error:
            self._show_error(self._t("Save to library"), error)
            return False
        self._refresh_library()
        self.statusBar().showMessage(self._t("Copy saved to the game library"), 4000)
        return True

    def _forget_game(self) -> None:
        item = self._library_list.currentItem()
        if item is not None:
            self._library.forget(item.data(QtCore.Qt.ItemDataRole.UserRole))
            self._refresh_library()

    def _refresh_library(self, *_args) -> None:
        if not hasattr(self, "_library_list"):
            return
        self._library_list.clear()
        for path in self._library.search(self._library_search.text()):
            name = Path(path).name
            if Path(path).parent == self._library.archive_folder:
                try:
                    root = read_sgf(path).games[0]
                    black = (root.values("PB") or [self._t("Black")])[0]
                    white = (root.values("PW") or [self._t("White")])[0]
                    name = f"{black} – {white} · {Path(path).stem[:7]}"
                except (ValueError, OSError):
                    pass
            tags = self._library.tags(path)
            item = QtWidgets.QListWidgetItem(name + ("  ·  " + ", ".join(tags) if tags else ""))
            item.setData(QtCore.Qt.ItemDataRole.UserRole, path)
            self._library_list.addItem(item)
        has_results = self._library_list.count() > 0
        if not has_results:
            self._library_empty.setText(
                self._t("No games match this search" if self._library_search.text().strip() else "No saved games yet")
            )
        self._library_stack.setCurrentWidget(self._library_list if has_results else self._library_empty)

    def _open_library_item(self, item: QtWidgets.QListWidgetItem) -> None:
        path = str(item.data(QtCore.Qt.ItemDataRole.UserRole))
        if not self._confirm_discard_changes():
            return
        if self._controller.load_sgf(path):
            self._library.touch(path)
            self._refresh_library()

    def _edit_library_tags(self) -> None:
        item = self._library_list.currentItem()
        path = str(item.data(QtCore.Qt.ItemDataRole.UserRole)) if item else self._controller.current_path
        if not path:
            self.statusBar().showMessage(self._t("Save game before adding it to the library"), 4000)
            return
        tags, accepted = QtWidgets.QInputDialog.getText(
            self, self._t("Game tags"), self._t("Comma separated tags"), text=", ".join(self._library.tags(path))
        )
        if accepted:
            self._library.set_tags(path, tags.split(","))
            self._refresh_library()

    def _save_current_comment(self) -> None:
        self._controller.set_current_comment(self._comment_editor.toPlainText())
        self.statusBar().showMessage(self._t("Comment saved to the current SGF node"), 3000)

    def _edit_game_info(self) -> None:
        fields = (
            ("PB", "Black player"),
            ("PW", "White player"),
            ("BR", "Black rank"),
            ("WR", "White rank"),
            ("DT", "Date"),
            ("EV", "Event"),
            ("RO", "Round"),
            ("RE", "Result"),
            ("KM", "Komi"),
            ("RU", "Rules"),
            ("TM", "Time limit (seconds)"),
            ("OT", "Overtime"),
        )
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle(self._t("Game information"))
        inputs: dict[str, QtWidgets.QLineEdit] = {}
        form = QtWidgets.QFormLayout()
        for identifier, label in fields:
            field = QtWidgets.QLineEdit(
                (self._controller.root.values(identifier) or [""])[0], dialog
            )
            if identifier == "RU":
                completions = QtWidgets.QCompleter(
                    ["Japanese", "Chinese", "Chinese-OGS", "AGA", "New Zealand", "Tromp-Taylor"], field
                )
                completions.setCaseSensitivity(QtCore.Qt.CaseSensitivity.CaseInsensitive)
                field.setCompleter(completions)
            inputs[identifier] = field
            form.addRow(self._t(label), field)
        handicap = QtWidgets.QComboBox(dialog)
        handicap.addItems(["0", *map(str, range(2, 10))])
        current = (self._controller.root.values("HA") or ["0"])[0]
        if handicap.findText(current) < 0:
            handicap.addItem(current)
        handicap.setCurrentText(current)
        handicap.setEnabled(self._controller.can_change_handicap)
        handicap.setToolTip(self._t("Set handicap before play. Custom setups are preserved."))
        form.addRow(self._t("Handicap"), handicap)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel,
            parent=dialog,
        )
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setText(self._t("OK"))
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Cancel).setText(self._t("Cancel"))
        error = QtWidgets.QLabel(dialog)
        error.setWordWrap(True)
        error.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        error.hide()

        def save_info() -> None:
            values = {key: field.text() for key, field in inputs.items()}
            if handicap.isEnabled() and current != handicap.currentText():
                values["HA"] = handicap.currentText()
            if self._controller.set_game_info(values):
                dialog.accept()
            else:
                error.setText(self._t("Check komi, handicap and the rules of all variations."))
                error.show()

        buttons.accepted.connect(save_info)
        buttons.rejected.connect(dialog.reject)
        layout = QtWidgets.QVBoxLayout(dialog)
        page = QtWidgets.QWidget()
        page.setLayout(form)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(page)
        layout.addWidget(scroll)
        layout.addWidget(error)
        layout.addWidget(buttons)
        dialog.resize(540, 660)
        dialog.exec()
        dialog.deleteLater()

    def _select_markup_tool(self, mode: str) -> None:
        self._pending_line_start = None
        self._board.set_markup_mode(mode)
        for action in self._markup_actions.actions():
            if action.data() == mode:
                action.setChecked(True)
                self._toolbar_status.setText(self._t("Play stones") if not mode else action.text())
                break
        if not mode:
            self.statusBar().clearMessage()
            return
        action = "two intersections" if mode in ("line", "arrow") else "one intersection"
        self.statusBar().showMessage(self._t("Click {target} on the board to add markup", target=self._t(action)), 5000)

    def _apply_markup(self, x: int, y: int, mode: str) -> None:
        if mode in ("line", "arrow"):
            if self._pending_line_start is None:
                self._pending_line_start = (x, y)
                self.statusBar().showMessage(self._t("Select the end point"), 5000)
                return
            x1, y1 = self._pending_line_start
            self._pending_line_start = None
            self._controller.add_line_markup(mode, x1, y1, x, y)
            return
        label = ""
        if mode == "label":
            label, accepted = QtWidgets.QInputDialog.getText(
                self, self._t("Text label…"), self._t("Label text")
            )
            if not accepted or not label:
                return
        self._controller.add_markup(mode, x, y, label)

    def _refresh_profile_summary(self) -> None:
        profile = AiProfile.from_settings(self._settings)
        model = Path(str(self._settings.value("engine_model", "")))
        program = Path(str(self._settings.value("engine_program", "")))
        if (self._review and not self._reviewing and not self._review_requested
                and (self._review_profile != profile or self._review_model != model)):
            self._review = None
            self._render_review()
            if not self._analysis_requested:
                self._analysis_status.clear()
        if model.is_file() and program.is_file():
            text = self._t("KataGo · {visits} visits · {seconds} s", visits=profile.search_visits,
                           seconds=profile.max_search_time_ms // 1000)
            self._profile_summary.setToolTip(model.name)
        else:
            text = self._t("Open AI Studio and set up a model first")
            self._profile_summary.setToolTip("")
        self._profile_summary.setText(text)

    def _engine_settings_key(self) -> tuple | None:
        """Identify the executable, weights and config without reading large files."""
        files = []
        try:
            for key in ("engine_program", "engine_model", "engine_config"):
                path = Path(str(self._settings.value(key, ""))).resolve(strict=True)
                info = path.stat()
                files.append((str(path), info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns))
        except (OSError, RuntimeError):
            return None
        return tuple(files), str(self._settings.value("engine_arguments", "gtp"))

    def preload_saved_engine(self) -> None:
        """Warm up the last configured engine, never auto-play or start a search."""
        if (self._discard_on_close or self._engine.status != GtpEngine.STOPPED
                or not self._settings.value("ai/preload", True, type=bool)):
            return
        if all(Path(str(self._settings.value(key, ""))).is_file()
               for key in ("engine_program", "engine_model")):
            self._start_engine_analysis(preload=True)

    def _start_engine_analysis(self, *, preload: bool = False) -> None:
        if not preload:
            self._analysis_dock.show()
        if self._engine.status == GtpEngine.ANALYZING:
            self._review_requested = False
            self._analysis_requested = False
            self._engine.stop_analysis()
            self._analysis_status.setText(self._t("Stopping analysis…"))
            return
        if self._engine.status == GtpEngine.READY:
            self._request_current_position_analysis()
            return
        if self._engine.status == GtpEngine.STARTING and self._engine.is_running:
            self._analysis_requested = True
            self._analysis_status.setText(self._t("Starting KataGo…"))
            return
        configured_program = str(self._settings.value("engine_program", ""))
        if not configured_program:
            self._analysis_requested = False
            self._analysis_status.setText(self._t("Open AI Studio and set up a model first"))
            return
        try:
            program = prepare_gtp_engine(configured_program)
            if not program.is_file():
                raise ValueError(self._t("KataGo executable was not found. Reinstall it in AI Studio."))
            config = Path(str(self._settings.value("engine_config", "")))
            if not config.is_file():
                config = ensure_gtp_config()
            model = Path(str(self._settings.value("engine_model", "")))
            if not model.is_file():
                raise ValueError(self._t("The selected AI model file is missing. Download or choose a model in AI Studio."))
            self._settings.setValue("engine_program", str(program))
            self._settings.setValue("engine_config", str(config))
            self._settings.sync()
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            self._analysis_requested = False
            self._analysis_status.setText(self._t("AI setup needs attention: {error}", error=error))
            self.statusBar().showMessage(str(error), 8000)
            logger.exception("Could not prepare KataGo for analysis")
            return
        try:
            arguments = list(shlex.split(self._settings.value("engine_arguments", "gtp")))
        except ValueError as error:
            self.statusBar().showMessage(self._t("Invalid engine arguments: {error}", error=error), 6000)
            return
        arguments = list(apply_config_argument(arguments, str(config)))
        arguments = list(apply_model_argument(arguments, str(model)))
        if "-override-config" not in arguments and not any(a.startswith("-override-config=") for a in arguments):
            # Keep finite search history and GTP color perspective consistent with analysis.
            options = "reportAnalysisWinratesAs=SIDETOMOVE,ignorePreRootHistory=true"
            arguments.extend(("-override-config", options + automatic_search_options(config)))
        self._analysis_requested = not (preload or self._review_requested or self._move_target)
        self._analysis_status.setText(self._t("Starting KataGo…"))
        logger.info("Starting KataGo for analysis: %s %s", program, arguments)
        self._loaded_engine_key = self._engine_settings_key()
        self._engine.start(
            EngineConfig(str(program), tuple(arguments), str(config.parent))
        )

    def _play_ai_move(self) -> None:
        """Pause streaming, ask for one bounded search and replay only its own result."""
        if (self._move_target or self._review_requested or self._reviewing
                or self.game.is_finished or self._engine_shutdown_waiting):
            return
        self._close_preview()
        self._move_target = self._current_analysis_position()
        self._move_resume = self._analysis_requested
        self._analysis_requested = self._analysis_restart_pending = False
        self._move_cancelled = False
        self._move_command = None
        self._ai_move_button.setEnabled(False)
        self._review_button.setEnabled(False)
        self._start_analysis_button.setEnabled(False)
        self._engine_progress.show()
        self._move_deadline.start(180_000)
        if self._engine.status == GtpEngine.ANALYZING:
            self._engine.stop_analysis()
        elif self._engine.status == GtpEngine.READY:
            self._request_ai_move()
        elif self._engine.status != GtpEngine.STARTING:
            self._start_engine_analysis()
            if self._engine.status not in (GtpEngine.STARTING, GtpEngine.READY):
                self._clear_move_request()

    def _request_ai_move(self) -> None:
        if self._move_command is not None or self._move_target is None:
            return
        if self._move_cancelled or self._move_target != self._current_analysis_position():
            self._complete_ai_move()
            return
        profile = AiProfile.from_settings(self._settings)
        player = "B" if self.game.to_play == BLACK else "W"
        self._analysis_status.setText(self._t("Choosing an AI move…"))
        self._move_deadline.start(profile.max_search_time_ms + 30_000)
        if self._sync_engine_position(self.game.replay_position()) is not None:
            self._move_command = self._engine.request_search(
                player, max_visits=profile.search_visits, max_time=profile.max_search_time_ms / 1000,
            )
        if self._move_command is None:
            self._position_sync_failed(self._t("AI move unavailable"))

    def _ai_move_finished(self, command_id: int, command: str, body: str) -> None:
        if command_id == self._move_command and command.startswith("kata-search "):
            self._complete_ai_move(body.strip().upper())

    def _clear_move_request(self) -> None:
        self._move_target = self._move_command = None
        self._move_resume = self._move_cancelled = False
        self._move_deadline.stop()
        self._engine_progress.hide()
        self._ai_move_button.setEnabled(not self.game.is_finished)
        self._review_button.setEnabled(True)
        self._start_analysis_button.setEnabled(True)

    def _complete_ai_move(self, vertex: str = "") -> None:
        resume = self._move_resume
        valid = (not self._move_cancelled and self._move_target == self._current_analysis_position()
                 and not self._engine_shutdown_waiting)
        self._clear_move_request()
        if valid and vertex:
            ok = self._play_vertex(vertex)
            self._analysis_status.setText(self._t("Engine ready" if ok else "AI move unavailable"))
        else:
            self._analysis_status.setText(self._t("AI move cancelled"))
        if resume and not self._engine_shutdown_waiting:
            self._request_current_position_analysis()

    def _move_timed_out(self) -> None:
        self._clear_move_request()
        self._analysis_requested = False
        self._engine.stop()
        self._analysis_status.setText(self._t("AI move unavailable"))

    def _start_analysis_button_clicked(self) -> None:
        """Start position analysis and cancel any queued review request."""
        if self._move_target or self._reviewing:
            return
        self._review_requested = False
        self._review_stop_button.setEnabled(False)
        self._start_engine_analysis()

    def _stop_engine_analysis(self) -> None:
        if self._move_target:
            self._move_cancelled = True
            self._move_resume = False
            self._analysis_status.setText(self._t("AI move cancelled"))
            return
        if self._reviewing or self._review_requested:
            self._stop_game_review(resume=False)
            return
        self._analysis_restart_pending = False
        self._analysis_requested = False
        self._engine.stop_analysis()

    def _engine_ready(self, name: str, version: str) -> None:
        if self._reviewing or self._move_target or self._engine.status != GtpEngine.READY:
            return
        self._analysis_status.setText(f"{name} · {version}")
        if self._review_requested:
            self._begin_game_review()
        elif self._analysis_requested:
            self._request_current_position_analysis()

    def _engine_status_changed(self, status: str) -> None:
        self._engine_progress.setVisible(status == GtpEngine.STARTING or self._move_target is not None)
        if self._move_target:
            if status == GtpEngine.READY:
                self._request_ai_move()
                return
            if status in (GtpEngine.ERROR, GtpEngine.STOPPED):
                self._clear_move_request()
        if (self._reviewing or self._review_requested) and status in (GtpEngine.ERROR, GtpEngine.STOPPED):
            self._finish_game_review(resume=False)
        if self._reviewing:
            return
        if status == GtpEngine.ERROR:
            self._analysis_status.setText(self._t("Engine error; see status message"))
        elif status == GtpEngine.STOPPED and self._analysis_requested:
            QtCore.QTimer.singleShot(0, self._start_engine_analysis)
        elif status == GtpEngine.STARTING:
            self._analysis_status.setText(self._t("Starting engine…"))
        elif status == GtpEngine.STOPPED:
            self._analysis_status.setText(self._t("Engine stopped"))
        elif status == GtpEngine.ANALYZING:
            self._analysis_status.setText(self._t("Analyzing current position…"))
        elif status == GtpEngine.READY and self._review_requested:
            self._begin_game_review()
        elif status == GtpEngine.READY and self._analysis_restart_pending and self._analysis_requested:
            self._request_current_position_analysis()

    def _engine_output_received(self, line: str) -> None:
        if self._engine.status != GtpEngine.STARTING:
            return
        message = line.casefold()
        if "autotun" in message or "opencl device" in message or "finding available gpu" in message:
            self._analysis_status.setText(self._t("Preparing GPU for first use…"))
        elif "neural net" in message or "loading model" in message:
            self._analysis_status.setText(self._t("Loading the selected AI model…"))

    def _sync_engine_position(self, replay: ReplayPosition) -> int | None:
        root = self._controller.root
        try:
            komi = float((root.values("KM") or ["6.5"])[0])
        except ValueError:
            komi = 6.5
        return self._engine.sync_position(replay, komi, (root.values("RU") or [""])[0])

    def _position_sync_failed(self, message: str) -> None:
        if self._move_target:
            self._clear_move_request()
        self._analysis_requested = self._analysis_restart_pending = False
        self._review_stones_command = None
        if self._reviewing:
            self._finish_game_review(resume=False)
        self._analysis_status.setText(message)

    def _request_current_position_analysis(self) -> None:
        self._analysis_requested = True
        self._analysis_restart_pending = False
        self._analysis_position = self._current_analysis_position()
        self._sync_engine_position(self.game.replay_position())
        player = "B" if self.game.to_play == BLACK else "W"
        self._engine.start_analysis(player, interval_ms=150)

    def _preview_candidate(self, vertex: str) -> None:
        candidate = self._analysis_data.get(vertex)
        if not candidate or self._reviewing:
            return
        sequence = candidate.principal_variation or (vertex,)
        if sequence[0].upper() != vertex.upper():
            sequence = (vertex, *sequence)
        preview = VariationPreview(self.game, sequence)
        if not preview.moves:
            return
        self._pv, self._pv_vertex = preview, vertex
        self._pv_callout = self._candidate_callout(candidate)
        self._update_callout()
        self._analysis_dock.show()
        self._analysis_dock.raise_()
        self._pv_panel.show()
        QtCore.QTimer.singleShot(0, self, lambda: self._analysis_scroll.ensureWidgetVisible(self._pv_panel))
        self._board.previewing_variation = True
        self._board.set_candidate_hints([])
        self._board.set_markup({})
        self._board.set_ownership((), 0)
        self._score_summary.hide()
        self._draw_preview()

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        editing = isinstance(self.focusWidget(), (QtWidgets.QLineEdit, QtWidgets.QPlainTextEdit))
        if not self._pv and not editing and event.key() == QtCore.Qt.Key.Key_Escape:
            self._select_markup_tool("")
            return
        if self._pv and not editing:
            if event.key() == QtCore.Qt.Key.Key_Escape:
                self._close_preview()
                return
            if event.key() in (QtCore.Qt.Key.Key_Left, QtCore.Qt.Key.Key_Right):
                self._step_preview(1 if event.key() == QtCore.Qt.Key.Key_Right else -1)
                return
        super().keyPressEvent(event)

    def _step_preview(self, delta: int) -> None:
        if self._pv:
            self._pv.seek(self._pv.step + delta)
            self._draw_preview()

    def _draw_preview(self) -> None:
        pv = self._pv
        self._pv_status.setText(self._t("Variation {vertex} · step {step}/{total}", vertex=self._pv_vertex,
                                        step=pv.step, total=len(pv.moves)) +
                                (" · " + self._t("Pass") if pv.step and pv.moves[pv.step-1].point is None else ""))
        self._pv_next.setEnabled(pv.step < len(pv.moves))
        self._pv_previous.setEnabled(pv.step > 0)
        self._board.set_game(pv.game)
        self._board.set_rule_markers(pv.markers())
        quick = self._qml_workspace.rootObject()
        if quick is not None:
            quick.setProperty("previewRows", [list(row) for row in pv.game.board])
            quick.setProperty("ruleMarkers", pv.markers())

    def _close_preview(self) -> None:
        if self._pv is None:
            return
        self._pv = None
        self._pv_vertex = self._pv_callout = ""
        self._pv_panel.hide()
        self._board.previewing_variation = False
        self._board.set_game(self.game)
        self._board.set_markup(self._controller.current_node.properties)
        if self._show_ownership.isChecked():
            self._board.set_ownership(self._latest_ownership, self.game.size)
        quick = self._qml_workspace.rootObject()
        if quick is not None:
            quick.setProperty("previewRows", [])
        self._refresh_estimate()
        self._refresh_candidate_hints()

    def _refresh_game_details(self) -> None:
        root = self._controller.root

        def prop(key, fallback):
            return (root.values(key) or [fallback])[0]

        title = f"{prop('PB', self._t('Black'))} – {prop('PW', self._t('White'))}"
        komi = self._t("Komi") + " " + prop("KM", "6.5")
        rules = prop("RU", "")
        if rules.startswith("{"):
            rules = self.game.rules or self._t("Rules")
        move = self._t("Move {number}", number=self._controller.moveCount)
        detail = " · ".join(filter(None, (title, move, komi, rules, prop("RE", ""))))
        event = prop("EV", "")
        if event:
            detail += " · " + event
        self._game_details.setText(detail)
        self._game_details.setToolTip(detail)

    @staticmethod
    def _candidate_callout(move: AnalysisMove) -> str:
        return move.vertex if move.winrate is None else f"{move.vertex} · {move.winrate*100:.1f}%"

    def _update_callout(self) -> None:
        top = next(iter(self._analysis_data.values()), None)
        label = self._pv_callout or (self._candidate_callout(top) if top else "")
        self._callout.setText(label)
        self._callout.setVisible(bool(label))

    def _candidate_icon(self, hint: CandidateHint) -> QtGui.QIcon:
        key = hint.fill, hint.best, hint.uncertain
        if key not in self._candidate_icons:
            image = QtGui.QPixmap(44, 44)
            image.fill(QtCore.Qt.GlobalColor.transparent)
            painter = QtGui.QPainter(image)
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            painter.setOpacity(.62 if hint.uncertain else 1)
            painter.setBrush(QtGui.QColor(hint.fill))
            painter.setPen(QtGui.QPen(QtGui.QColor("#0ac8fa" if hint.best else "#667381"), 5 if hint.best else 1))
            painter.drawEllipse(QtCore.QRectF(4, 4, 36, 36))
            painter.end()
            self._candidate_icons[key] = QtGui.QIcon(image)
        return self._candidate_icons[key]

    def _refresh_candidate_hints(self) -> None:
        if self._reviewing:
            return
        self._update_callout()
        root_score = self._last_root_metrics[1] if self._last_root_metrics else None
        if self.game.to_play == WHITE and root_score is not None:
            root_score = -root_score
        color = "B" if self.game.to_play == BLACK else "W"
        child_points = {v for child in self._controller.current_node.children for v in child.values(color)}
        hints = []
        role = QtCore.Qt.ItemDataRole.UserRole
        rows = self._candidate_list
        rows.setVisible(bool(self._analysis_data))
        current = rows.currentItem()
        selected = self._pv_vertex or (current.data(role) if current else None)
        scroll = rows.verticalScrollBar().value()
        selected_index = -1
        for index, move in enumerate(self._analysis_data.values()):
            hint = CandidateHint.for_move(move, self.game.size, root_score, child_points)
            if hint:
                hints.append(hint)
            score = "—" if move.score_lead is None else f"{move.score_lead:+.1f}"
            loss = loss_label(root_score, move.score_lead)
            text = f"{index+1}   {self._candidate_callout(move)}  ·  {score} {self._t('pts')}"
            text += "\n" + self._t("{visits} visits · {loss} pts lost", visits=f"{move.visits:,}", loss=loss)
            if index >= rows.count():
                rows.addItem(QtWidgets.QListWidgetItem())
            item = rows.item(index)
            item.setData(role, move.vertex)
            item.setText(text)
            item.setIcon(self._candidate_icon(hint) if hint else QtGui.QIcon())
            if move.vertex == selected:
                selected_index = index
        while rows.count() > len(self._analysis_data):
            rows.takeItem(rows.count()-1)
        if rows.currentRow() != selected_index:
            rows.setCurrentRow(selected_index)
        rows.verticalScrollBar().setValue(scroll)
        if not self._pv:
            self._board.set_candidate_hints(hints)

    def _analysis_updated(self, moves: tuple[AnalysisMove, ...]) -> None:
        if self._reviewing or self._analysis_restart_pending or not self._analysis_requested:
            return
        ordered = sorted(moves, key=lambda move: (
            move.order if move.order is not None else 999, -move.visits,
        ))
        self._analysis_data = {move.vertex: move for move in ordered[:8]}
        self._refresh_candidate_hints()

    def _root_info_updated(self, root: AnalysisRoot) -> None:
        if self._reviewing:
            self._review_root_info(root)
            return
        if self._analysis_restart_pending or not self._analysis_requested or root.winrate is None:
            return
        perspective = self.game.to_play
        black_winrate = root.winrate if perspective == BLACK else 1.0 - root.winrate
        score = root.score_lead
        if perspective == WHITE and score is not None:
            score = -score
        self._last_root_metrics = (black_winrate, score, root.visits)
        self._refresh_candidate_hints()
        self._set_root_summary(*self._last_root_metrics)

    def _set_root_summary(self, black_winrate: float, score_lead: float | None, visits: int) -> None:
        black = self.game.to_play == BLACK
        winrate = black_winrate if black else 1 - black_winrate
        score = score_lead if black or score_lead is None else -score_lead
        self._analysis_summary.setText(self._t(
            "{side} to play · {rate:.1f}% · {lead} pts · {visits} visits",
            side=self._t("Black" if black else "White"), rate=winrate * 100,
            lead="—" if score is None else f"{score:+.1f}", visits=f"{visits:,}",
        ))

    def _ownership_updated(self, values: tuple[float, ...]) -> None:
        if self._reviewing or self._analysis_restart_pending or not self._analysis_requested:
            return
        if len(values) != self.game.size ** 2:
            return
        # GTP uses the player to move. Both renderers expect white-positive.
        self._latest_ownership = values if self.game.to_play == WHITE else tuple(-v for v in values)
        self._show_ownership.setEnabled(True)
        if self._show_ownership.isChecked() and not self._pv:
            self._board.set_ownership(self._latest_ownership, self.game.size)

    def _set_review_controls(self, active: bool) -> None:
        self._ai_move_button.setEnabled(not active and not self.game.is_finished)
        self._review_stop_button.setEnabled(active)
        self._review_button.setEnabled(not active)
        self._start_analysis_button.setEnabled(not active)

    def _start_game_review(self) -> None:
        if self._move_target or self._reviewing or self._review_requested:
            return
        if not self._settings.value("engine_program", ""):
            self._analysis_status.setText(self._t("Open AI Studio and set up a model first"))
            return
        self._close_preview()
        self._board.set_candidate_hints([])
        self._candidate_list.clear()
        self._candidate_list.hide()
        self._analysis_data.clear()
        self._update_callout()
        self._last_root_metrics = None
        self._analysis_summary.clear()
        self._latest_ownership = ()
        self._show_ownership.setEnabled(False)
        self._board.set_ownership((), 0)
        self._review = GameReview(self._controller.session)
        self._review_profile = AiProfile.from_settings(self._settings)
        self._review_model = Path(str(self._settings.value("engine_model", "")))
        self._review_resume_analysis = self._analysis_requested
        self._analysis_requested = self._analysis_restart_pending = False
        self._review_requested = True
        self._set_review_controls(True)
        self._render_review()
        if self._engine.status == GtpEngine.READY:
            self._begin_game_review()
        elif self._engine.status == GtpEngine.ANALYZING:
            self._engine.stop_analysis()
        elif not self._engine.is_running:
            self._start_engine_analysis()
            if self._engine.status not in (GtpEngine.READY, GtpEngine.STARTING):
                self._review_requested = False
                self._set_review_controls(False)

    def _begin_game_review(self) -> None:
        if not self._review_requested or self._engine.status != GtpEngine.READY:
            return
        self._review_requested = False
        self._reviewing = True
        # Capture the identity of the running engine, not a pending selection.
        engine_key = getattr(self, "_loaded_engine_key", None)
        if self._review_cache is None:
            path = self._recovery_path.with_name("review-cache-v1.json") if engine_key else None
            self._review_cache = ReviewCache(path)
        if not engine_key:
            engine_key = tuple(str(self._settings.value(key, "")) for key in (
                "engine_program", "engine_model", "engine_config", "engine_arguments"))
        self._review.use_cache(self._review_cache, engine_key, self._review_profile.to_json())
        self._review_next_position()

    def _review_next_position(self) -> None:
        try:
            reused = self._review.reused
            frame = self._review.advance()
        except SgfError as error:
            self._stop_game_review()
            self.statusBar().showMessage(str(error), 7000)
            return
        if frame is None:
            self._finish_game_review()
            return
        if self._review.reused != reused:
            self._render_review()
        self._review_winrate = None
        self._review_stones_command = self._sync_engine_position(frame.replay)
        if self._review_stones_command is None:
            self._stop_game_review(resume=False)
            return
        self._analysis_status.setText(self._review_status())

    def _engine_response_received(self, command_id: int, command: str, _body: str) -> None:
        if self._reviewing and command_id == self._review_stones_command:
            # responseReceived precedes positionFailed: let the engine commit
            # the setup before starting a search, and ignore stale completions.
            QtCore.QTimer.singleShot(0, self, lambda: self._begin_review_sample(command_id))
        elif self._reviewing and command_id == self._review_search_command:
            self._review_search_command = None
            if self._review_cancelling:
                self._finish_game_review()
            else:
                self._complete_review_sample()

    def _begin_review_sample(self, command_id: int) -> None:
        if not self._reviewing or command_id != self._review_stones_command:
            return
        self._review_stones_command = None
        player = "B" if self._review.frame.to_play == BLACK else "W"
        self._review_search_command = self._engine.request_search(
            player, max_visits=self._review_profile.search_visits,
            max_time=self._review_profile.max_search_time_ms / 1000, include_analysis=True,
        )
        if self._review_search_command is None:
            self._stop_game_review(resume=False)

    def _review_root_info(self, root: AnalysisRoot) -> None:
        if self._review_search_command is None or self._review_cancelling:
            return
        # Only commit the last valid root report on the matching GTP reply.
        if root.winrate is not None and 0 <= root.winrate <= 1:
            self._review_winrate = root.winrate

    def _complete_review_sample(self) -> None:
        if self._review_winrate is None:
            number = self._review.frame.move
            self._stop_game_review()
            self.statusBar().showMessage(self._t("No win rate returned for move {number}", number=number), 7000)
            return
        self._review.record(self._review_winrate)
        self._render_review()
        self._review_next_position()

    def _stop_game_review(self, *, resume: bool = True) -> None:
        if not (self._review_requested or self._reviewing):
            return
        if self._review_search_command is not None:
            # A bounded kata-search_analyze is not a stoppable kata-analyze
            # stream. Discard the pending sample and prevent another AI action
            # from consuming its reports until its own reply has drained.
            self._review_cancelling = True
            self._review_resume_analysis &= resume
            self._review_stop_button.setEnabled(False)
            self._render_review()
            self._analysis_status.setText(self._review_status())
            return
        self._finish_game_review(resume=resume)
        if self._engine.status == GtpEngine.ANALYZING and not self._analysis_requested:
            self._engine.stop_analysis()

    def _finish_game_review(self, *, resume: bool = True) -> None:
        if self._review_cache is not None:
            self._review_cache.flush()
        self._review_requested = self._reviewing = False
        self._review_stones_command = None
        self._review_search_command = None
        self._review_cancelling = False
        self._set_review_controls(False)
        self._render_review()
        self._analysis_status.setText(self._review_status())
        if resume and self._review_resume_analysis:
            if self._engine.status == GtpEngine.READY:
                self._request_current_position_analysis()
            elif self._engine.status in (GtpEngine.ANALYZING, GtpEngine.STARTING):
                self._analysis_requested = self._analysis_restart_pending = True
                self._engine.stop_analysis()

    def _review_status(self) -> str:
        review = self._review
        if review is None:
            return self._t("Review stopped")
        cached = " · " + self._t("{count} cached", count=review.reused) if review.reused else ""
        if self._reviewing and not self._review_cancelling and review.frame:
            return self._t("Reviewing move {number} ({current}/{total})…", number=review.frame.move,
                           current=review.completed + 1, total=review.total) + cached
        if review.completed == review.total:
            return self._t("Review complete · {positions} positions · {swings} major swings",
                           positions=review.completed, swings=len(review.highlights)) + cached
        return self._t("Review stopped · {completed}/{total} positions",
                       completed=review.completed, total=review.total) + cached

    def _render_review(self) -> None:
        points = self._review.points if self._review else []
        self._analysis_graph.set_points([(p.move, p.white_winrate) for p in points])
        self._analysis_graph.setVisible(bool(points))
        self._review_slider.setVisible(bool(points))
        self._review_rate.setWordWrap(True)
        self._review_rate.setVisible(bool(points))
        self._review_findings.clear()
        if points:
            self._sync_review_cursor()
            for point in self._review.highlights:
                item = QtWidgets.QListWidgetItem(self._t(
                    "Move {number} · Win-rate swing {swing:.1f} pp",
                    number=point.move, swing=point.swing * 100,
                ))
                item.setData(QtCore.Qt.ItemDataRole.UserRole, point.move)
                self._review_findings.addItem(item)
            if (not self._reviewing or self._review_cancelling) and not self._review_findings.count():
                item = QtWidgets.QListWidgetItem(self._t("No swing above 12 percentage points"))
                item.setFlags(QtCore.Qt.ItemFlag.NoItemFlags)
                self._review_findings.addItem(item)
        else:
            with QtCore.QSignalBlocker(self._review_slider):
                self._review_slider.setRange(0, 0)
            self._analysis_graph.set_current_move(None)
        self._review_findings.setVisible(bool(self._review_findings.count()))

    def _sync_review_cursor(self) -> None:
        if not self._review or not self._review.points:
            return
        points = self._review.points
        selected = next((p for p in points if p.node is self._controller.current_node), None)
        if selected is None:
            selected = next((p for p in points if p.move == self._review_slider.value()), points[0])
        with QtCore.QSignalBlocker(self._review_slider):
            self._review_slider.setRange(points[0].move, points[-1].move)
            self._review_slider.setValue(selected.move)
        label = self._t("Move {number} · White win rate {rate:.1f}%", number=selected.move,
                        rate=selected.white_winrate * 100)
        self._review_rate.setText(label)
        self._review_slider.setAccessibleName(label)
        self._analysis_graph.set_current_move(selected.move)

    def _jump_to_review_move(self, item: QtWidgets.QListWidgetItem | int) -> None:
        if not self._review:
            return
        move = item if isinstance(item, int) else item.data(QtCore.Qt.ItemDataRole.UserRole)
        point = next((p for p in self._review.points if p.move == move), None)
        if point and point.node is not self._controller.current_node:
            self._controller.navigate_to(point.node)

    def _apply_layout_preset(self, preset: str) -> None:
        """Show panels suited to playing, reviewing, or studying."""
        self._tree_dock.show()
        self._comments_dock.setVisible(preset != "play")
        self._analysis_dock.setVisible(preset == "review")
        self._library_dock.setVisible(preset == "study")
        self._controls_dock.show()
        focus_panel = {"play": self._tree_dock, "review": self._analysis_dock, "study": self._library_dock}[preset]
        if not focus_panel.isFloating():
            focus_panel.raise_()
        self.statusBar().showMessage(self._t(f"{preset.title()} layout"), 2500)

    def _play_selected_candidate(self, *_args) -> None:
        item = self._candidate_list.currentItem()
        if self._move_target or self._review_requested or self._reviewing or (not self._pv_vertex and item is None):
            return
        vertex = self._pv_vertex or str(item.data(QtCore.Qt.ItemDataRole.UserRole))
        self._play_vertex(vertex)

    def _play_vertex(self, vertex: str) -> bool:
        if vertex.casefold() == "pass":
            return self._controller.pass_turn()
        columns = "ABCDEFGHJKLMNOPQRSTUVWXYZ"[:self.game.size]
        if not 2 <= len(vertex) <= 3 or vertex[0] not in columns or not vertex[1:].isdecimal():
            return False
        x = columns.index(vertex[0])
        y = self.game.size - int(vertex[1:])
        if not 0 <= y < self.game.size or not self._controller.play_at(x, y):
            return False
        self._play_move_sounds()
        return True

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if not self._discard_on_close:
            if not self._confirm_discard_changes():
                event.ignore()
                return
            self._discard_on_close = True
        if self._review_cache is not None:
            self._review_cache.flush()
        if self._engine.is_running:
            event.ignore()
            if not self._engine_shutdown_waiting:
                self._engine_shutdown_waiting = True
                self._analysis_requested = False
                self._review_requested = False
                self._analysis_status.setText(self._t("Stopping KataGo before closing…"))
                self._engine.statusChanged.connect(self._close_after_engine_shutdown)
                self._engine.stop()
            return
        self._recovery_timer.stop()
        self._remove_recovery()
        # Never respawn a detached window over another app on the next launch.
        if not any(dock.isFloating() for dock in self.findChildren(QtWidgets.QDockWidget)):
            self._settings.setValue("workspace/panels", self.saveState(1))
        super().closeEvent(event)

    def _close_after_engine_shutdown(self, status: str) -> None:
        if status not in (GtpEngine.STOPPED, GtpEngine.ERROR) or self._engine.is_running:
            return
        self._engine.statusChanged.disconnect(self._close_after_engine_shutdown)
        QtCore.QTimer.singleShot(0, self.close)

    def _show_error(self, title: str, error: Exception) -> None:
        QtWidgets.QMessageBox.critical(self, title, str(error))

    def _open_settings(self) -> None:
        original = (
            self._font_size,
            self._ui_theme,
            self._motion_level,
            self._stone_sound.selected_sound,
            str(self._settings.value("board_material", "Night sky")),
            str(self._settings.value("stone_material", "Moonstone")),
            int(self._settings.value("material_strength", 100)),
            self._settings.value("show_performance", False, type=bool),
        )
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle(self._t("NightyGo Preferences"))
        font_size = QtWidgets.QSpinBox(dialog)
        font_size.setRange(10, 30)
        font_size.setSuffix(" pt")
        font_size.setValue(self._font_size)
        motion_selector = QtWidgets.QComboBox(dialog)
        for level, label in (("off", "Off"), ("subtle", "Subtle"), ("full", "Full")):
            motion_selector.addItem(self._t(label), level)
        motion_selector.setCurrentIndex(motion_selector.findData(self._motion_level))
        theme_selector = QtWidgets.QComboBox(dialog)
        for theme in ("Dark", "Warm light", "Mimi Mode", "High contrast"):
            theme_selector.addItem(self._t(theme), theme)
        theme_selector.setCurrentIndex(theme_selector.findData(self._ui_theme))

        sound_selector = QtWidgets.QComboBox(dialog)
        for sound in StonePlacementSound.available_sounds():
            sound_selector.addItem(self._t(sound), sound)
        saved_sound = self._settings.value(
            "placement_sound", StonePlacementSound.available_sounds()[0]
        )
        if saved_sound in StonePlacementSound.available_sounds():
            sound_selector.setCurrentIndex(sound_selector.findData(saved_sound))
        preview_button = QtWidgets.QPushButton(self._t("Preview"), dialog)
        preview_button.clicked.connect(
            lambda: self._stone_sound.play(sound_selector.currentData())
        )
        sound_row = QtWidgets.QHBoxLayout()
        sound_row.addWidget(sound_selector, 1)
        sound_row.addWidget(preview_button)

        board_selector = QtWidgets.QComboBox(dialog)
        for material in BoardWidget.available_board_materials():
            board_selector.addItem(self._t(material), material)
        board_selector.setCurrentIndex(board_selector.findData(
            self._settings.value("board_material", "Night sky")
        ))
        stone_selector = QtWidgets.QComboBox(dialog)
        for material in STONE_MATERIALS:
            stone_selector.addItem(self._t(material), material)
        stone_selector.setCurrentIndex(stone_selector.findData(
            self._settings.value("stone_material", "Moonstone")
        ))
        stone_preview_row = QtWidgets.QHBoxLayout()
        stone_preview_labels = []
        for color, label_text in ((BLACK, self._t("Black")), (WHITE, self._t("White"))):
            preview_label = QtWidgets.QLabel(label_text, dialog)
            preview_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            preview_label.setMinimumSize(74, 78)
            preview_label.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
            stone_preview_row.addWidget(preview_label)
            stone_preview_labels.append((preview_label, color))

        def update_stone_previews(*_args) -> None:
            material_name = str(stone_selector.currentData() or "Traditional")
            material = STONE_MATERIALS[material_name]
            for preview_label, color in stone_preview_labels:
                pixmap = stone_pixmap(color, material).scaled(
                    54,
                    54,
                    QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                    QtCore.Qt.TransformationMode.SmoothTransformation,
                )
                preview_label.setPixmap(pixmap)

        stone_selector.currentIndexChanged.connect(update_stone_previews)
        update_stone_previews()
        preset_selector = QtWidgets.QComboBox(dialog)
        for label in ("Custom", "Quiet wood", "Aurora night", "Moonlit study", "Mimi Mode"):
            preset_selector.addItem(self._t(label), label)
        current_board = str(self._settings.value("board_material", "Night sky"))
        current_stone = str(self._settings.value("stone_material", "Moonstone"))
        presets = {
            "Quiet wood": ("Warm light", "Classic wood", "Traditional"),
            "Aurora night": ("Dark", "Starfield", "Starfield"),
            "Moonlit study": ("Dark", "Night sky", "Moonstone"),
            "Mimi Mode": ("Mimi Mode", "Mimi · Cream board", "Mimi · Cat ears"),
        }
        active_preset = next((name for name, values in presets.items()
                              if values == (self._ui_theme, current_board, current_stone)), "Custom")
        preset_selector.setCurrentIndex(preset_selector.findData(active_preset))
        material_strength = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal, dialog)
        material_strength.setRange(25, 100)
        material_strength.setValue(original[6])
        performance_overlay = QtWidgets.QCheckBox(self._t("Show board FPS"), dialog)
        performance_overlay.setChecked(original[7])
        form = QtWidgets.QFormLayout()
        form.addRow(self._t("Application font size"), font_size)
        form.addRow(self._t("Application theme"), theme_selector)
        board_size = QtWidgets.QComboBox(dialog)
        board_size.setObjectName("boardSize")
        board_size.addItems(["9", "13", "19"])
        if board_size.findText(str(self.game.size)) < 0:
            board_size.addItem(str(self.game.size))
        board_size.setCurrentText(str(self.game.size))
        form.addRow(self._t("Board size"), board_size)
        form.addRow(self._t("Motion effects"), motion_selector)
        form.addRow(self._t("Go stone placement sound"), sound_row)
        form.addRow(self._t("Board texture"), board_selector)
        form.addRow(self._t("Stone texture"), stone_selector)
        form.addRow(self._t("Stone preview"), stone_preview_row)
        form.addRow(self._t("Visual preset"), preset_selector)
        form.addRow(self._t("Material strength"), material_strength)
        form.addRow(self._t("Performance"), performance_overlay)
        preload = QtWidgets.QCheckBox(self._t("Load the last model at startup"), dialog)
        preload.setChecked(self._settings.value("ai/preload", True, type=bool))
        form.addRow(self._t("AI Studio…"), preload)
        preview_hint = QtWidgets.QLabel(
            self._t("Changes preview immediately. OK saves them; Cancel restores the previous settings."),
            dialog,
        )
        preview_hint.setWordWrap(True)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel,
            parent=dialog,
        )
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setText(self._t("OK"))
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Cancel).setText(self._t("Cancel"))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout = QtWidgets.QVBoxLayout(dialog)
        form.setRowWrapPolicy(QtWidgets.QFormLayout.RowWrapPolicy.WrapLongRows)
        scroll = QtWidgets.QScrollArea(dialog)
        scroll.setWidgetResizable(True)
        page = QtWidgets.QWidget()
        page.setLayout(form)
        scroll.setWidget(page)
        layout.addWidget(scroll)
        dialog.resize(740, 680)
        layout.addWidget(preview_hint)
        layout.addWidget(buttons)

        def apply_selection(*_args) -> None:
            preset = preset_selector.currentData()
            selections = (theme_selector.currentData(), board_selector.currentData(), stone_selector.currentData())
            if preset != "Custom" and presets.get(preset) != selections:
                with QtCore.QSignalBlocker(preset_selector):
                    preset_selector.setCurrentIndex(0)
            self._apply_preferences_preview(
                font_size.value(),
                theme_selector.currentData() or original[1],
                str(motion_selector.currentData() or original[2]),
                sound_selector.currentData() or original[3],
                board_selector.currentData() or original[4],
                stone_selector.currentData() or original[5],
                material_strength.value(),
                performance_overlay.isChecked(),
            )

        def select_preset(_index) -> None:
            values = presets.get(preset_selector.currentData())
            if values:
                for selector, value in zip((theme_selector, board_selector, stone_selector), values):
                    with QtCore.QSignalBlocker(selector):
                        selector.setCurrentIndex(selector.findData(value))
                update_stone_previews()
            apply_selection()

        preset_selector.currentIndexChanged.connect(select_preset)
        for control, signal in (
            (font_size, font_size.valueChanged),
            (theme_selector, theme_selector.currentIndexChanged),
            (motion_selector, motion_selector.currentIndexChanged),
            (sound_selector, sound_selector.currentIndexChanged),
            (board_selector, board_selector.currentIndexChanged),
            (stone_selector, stone_selector.currentIndexChanged),
            (material_strength, material_strength.valueChanged),
            (performance_overlay, performance_overlay.toggled),
        ):
            signal.connect(apply_selection)
        apply_selection()

        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            self._apply_preferences_preview(*original)
            dialog.deleteLater()
            return

        next_size = int(board_size.currentText())
        if next_size != self.game.size:
            if not self._confirm_discard_changes():
                self._apply_preferences_preview(*original)
                dialog.deleteLater()
                return
            self._settings.setValue("board_size", next_size)
            self._controller.new_game(next_size)

        size = font_size.value()
        theme = theme_selector.currentData()
        selected_motion = str(motion_selector.currentData())
        selected_sound = sound_selector.currentData()
        selected_board = board_selector.currentData()
        selected_stones = stone_selector.currentData()
        selected_strength = material_strength.value()
        show_performance = performance_overlay.isChecked()
        self._settings.setValue("ai/preload", preload.isChecked())
        self._settings.setValue("font_size", size)
        self._settings.setValue("ui_theme", theme)
        self._settings.setValue("motion_level", selected_motion)
        self._settings.setValue("animations_enabled", selected_motion != "off")
        self._settings.setValue("placement_sound", selected_sound)
        self._settings.setValue("board_material", selected_board)
        self._settings.setValue("stone_material", selected_stones)
        self._settings.setValue("material_strength", selected_strength)
        self._settings.setValue("show_performance", show_performance)
        self._apply_preferences_preview(
            size, theme, selected_motion, selected_sound, selected_board, selected_stones,
            selected_strength, show_performance
        )
        dialog.deleteLater()
        logger.info(
            "Preferences updated: font=%d pt, board=%s, stones=%s, motion=%s, sound=%s",
            size,
            selected_board,
            selected_stones,
            selected_motion,
            selected_sound,
        )

    def _apply_preferences_preview(
        self,
        size: int,
        theme: str,
        motion: str,
        sound: str,
        board_material: str,
        stone_material: str,
        material_strength: int = 100,
        show_performance: bool = False,
    ) -> None:
        """Apply a live Preferences preview without persisting it."""
        self._set_font_size(size)
        self._apply_theme(theme)
        self._motion_level = motion
        self._stone_sound.set_sound(sound)
        self._board.set_motion_level(motion)
        self._board.set_board_material(board_material)
        self._board.set_stone_material(stone_material)
        self._board.set_material_strength(material_strength)
        self._board.set_performance_overlay(show_performance)
        self._game_tree.set_motion_level(motion)
        self._game_tree.set_stone_material(stone_material)
        self._qml_workspace.rootContext().setContextProperty("uiTheme", theme)
        self._qml_workspace.rootContext().setContextProperty("boardMaterialName", board_material)
        self._qml_workspace.rootContext().setContextProperty("stoneMaterialName", stone_material)
        self._qml_workspace.rootContext().setContextProperty("motionLevel", motion)
        self._qml_workspace.rootContext().setContextProperty(
            "materialStrength", material_strength / 100.0
        )

    def _open_model_center(self) -> None:
        if self._move_target or self._reviewing or self._review_requested:
            self.statusBar().showMessage(self._t("Stop the current AI task first."), 3500)
            return
        dialog = ModelCenterDialog(self._settings, self)
        dialog.profileChanged.connect(self._refresh_profile_summary)
        dialog.modelSelected.connect(self._model_selected)
        dialog.exec()

    def _model_selected(self, path: str) -> None:
        self._refresh_profile_summary()
        logger.info("AI model selected: %s", path)
        self._analysis_requested = True
        # Profile limits are per search. Don't discard a warmed engine or an
        # ongoing analysis just because the same network was selected again.
        if (self._engine.is_running and self._loaded_engine_key is not None
                and self._engine.status in (GtpEngine.READY, GtpEngine.STARTING, GtpEngine.ANALYZING)
                and path == str(self._settings.value("engine_model", ""))
                and self._loaded_engine_key == self._engine_settings_key()):
            if self._engine.status == GtpEngine.READY:
                self._request_current_position_analysis()
            return
        self._analysis_status.setText(self._t("Starting AI analysis…"))
        if self._engine.is_running:
            self._engine.stop()
        else:
            QtCore.QTimer.singleShot(0, self._start_engine_analysis)

    def _select_engine_program(self, field: QtWidgets.QLineEdit) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "Select KataGo executable",
            field.text() or str(Path.home()),
            "All files (*)",
        )
        if path:
            field.setText(path)

    def _set_font_size(self, size: int) -> None:
        self._font_size = size
        font = QtWidgets.QApplication.font()
        installed_families = set(QtGui.QFontDatabase.families())
        preferred_family = next(
            (family for family in ("Inter", "Noto Sans", "Segoe UI", "Helvetica Neue", "Arial") if family in installed_families),
            font.family(),
        )
        font.setFamily(preferred_family)
        font.setPointSize(size)
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.setFont(font)
        self.setFont(font)
        for widget in self.findChildren(QtWidgets.QWidget):
            widget.setFont(font)
        analysis_graph = getattr(self, "_analysis_graph", None)
        if analysis_graph is not None:
            analysis_graph.set_font_size(size)
        qml_workspace = getattr(self, "_qml_workspace", None)
        if qml_workspace is not None:
            qml_workspace.rootContext().setContextProperty("uiFontSize", size)
        game_tree = getattr(self, "_game_tree", None)
        if game_tree is not None:
            game_tree.set_font_size(size)

    def _apply_theme(self, theme: str) -> None:
        """Apply the shared NightyGo component theme."""
        self._ui_theme = theme
        apply_application_theme(theme, getattr(self, "_font_size", 14))
        if hasattr(self, "_board"):
            self._board.set_ui_theme(theme)
        if hasattr(self, "_game_tree"):
            self._game_tree.set_theme(theme)
        if hasattr(self, "_analysis_graph"):
            self._analysis_graph.set_theme(theme)
        if hasattr(self, "_qml_workspace"):
            self._qml_workspace.rootContext().setContextProperty("uiTheme", theme)

    def _refresh_navigation(self, *_args) -> None:
        self._next_button.setEnabled(self._controller.session.can_advance)

    def _populate_variations(self, selected_index: int = 0) -> None:
        children = self._controller.current_node.children
        self._variations.blockSignals(True)
        self._variations.clear()
        if not children:
            self._variations.addItem(self._t("Main line"))
        else:
            self._variations.addItem(self._t("Main line"))
            for number in range(2, len(children) + 1):
                self._variations.addItem(self._t("Variation {number}", number=number))
        self._variations.setCurrentIndex(min(max(0, selected_index), self._variations.count() - 1))
        self._variations.setEnabled(len(children) > 1)
        self._variations.blockSignals(False)

    def _refresh_collection_selector(self) -> None:
        selector = self._collection_selector
        games = self._controller.collection.games
        selector.setVisible(len(games) > 1)
        if len(games) < 2:
            return
        selector.setAccessibleName(self._t("Games in this SGF"))
        selector.setToolTip(self._t("Games in this SGF"))
        selector.clear()
        for index, root in enumerate(games, start=1):
            title = self._t("Game {number} of {count}", number=index, count=len(games))
            names = [value[0] for key in ("PB", "PW") if (value := root.values(key))]
            detail = (root.values("GN") or [" · ".join(names)])[0]
            selector.addItem(f"{title} — {detail}" if detail else title)
        selector.setCurrentIndex(self._controller.game_index)

    def _select_collection_game(self, index: int) -> None:
        if not self._controller.select_game(index):
            self._collection_selector.setCurrentIndex(self._controller.game_index)

    def _tree_node_selected(self, node) -> None:
        if node is self._controller.current_node:
            return
        self._controller.navigate_to(node)

    def _refresh_tree_counts(self) -> None:
        total = branches = 0
        pending = [self._controller.root]
        while pending:
            node = pending.pop()
            total += 1
            branches += max(0, len(node.children)-1)
            pending.extend(node.children)
        self._tree_counts.setText(self._t(
            "Nodes: {nodes} · Variations: {branches}", nodes=total, branches=branches,
        ))

    def _refresh_tree(self) -> None:
        self._refresh_tree_counts()
        self._game_tree.set_tree(
            self._controller.root,
            self._controller.current_node,
            self.game.size,
        )

    def _current_analysis_position(self):
        return (self._controller.game, tuple(self._controller.root.values("KM")), tuple(self._controller.root.values("RU")))

    def _refresh_estimate(self) -> None:
        if self._pv:
            self._draw_preview()
            return
        territory = self._territory_toggle.isChecked()
        life = self._life_toggle.isChecked()
        markers = []
        lines = []
        if territory or life:
            key = (self.game, tuple(self._controller.root.values("KM")))
            if key != self._score_key:
                if self._estimator is None:
                    self._estimator = RuleEstimator()
                try:
                    komi = float(key[1][0]) if key[1] else 6.5
                except ValueError:
                    komi = 6.5
                self._score_result = self._estimator.estimate(self.game, komi)
                self._score_key = key
            result = self._score_result
            markers = board_markers(result, territory, life)
            if territory:
                leader = self._t("Even score") if result["winner"] == "0" else self._t(
                    "{side} leads by {diff:g} pts", side=self._t("Black" if result["winner"] == "B" else "White"),
                    diff=result["diff"],
                )
                lines.append(self._t("Area estimate · Black {black:g} · White {white:g} (komi {komi:g}) · ■ enclosed · ○ influence",
                                     black=result["black"], white=result["white"], komi=result["komi"]) + " · " + leader)
            if life:
                lines.append(self._t("Groups · × likely dead {dead} · ○ possible seki {seki} · ◇ ko {ko} · ? unsettled {uncertain}",
                                     dead=result["deadGroupCount"], seki=result.get("sekiGroups", 0),
                                     ko=int(result.get("koCount", 0)), uncertain=result.get("unsettledGroups", 0)))
        self._score_summary.setText("\n".join(lines))
        self._score_summary.setVisible(bool(lines))
        self._board.set_rule_markers(markers)
        if self._qml_workspace.rootObject() is not None:
            self._qml_workspace.rootObject().setProperty("ruleMarkers", markers)

    def _refresh(self) -> None:
        self._close_preview()
        if self._displayed_root is not self._controller.root:
            self._displayed_root = self._controller.root
        if self._review and not self._review.is_valid(self._controller.root):
            self._stop_game_review(resume=False)
            self._review = None
            self._render_review()
        self._refresh_collection_selector()
        self.game = self._controller.game
        self._refresh_game_details()
        self.setWindowTitle("NightyGo" + (" *" if self._controller.isDirty else ""))
        if self._move_target and self._move_target != self._current_analysis_position():
            self._move_cancelled = True
        self._ai_move_button.setEnabled(not (
            self._move_target or self._review_requested or self._reviewing or self.game.is_finished
        ))
        position_changed = self._analysis_position != self._current_analysis_position()
        if position_changed and self._analysis_requested and self._engine.status == GtpEngine.ANALYZING:
            self._analysis_restart_pending = True
            self._engine.stop_analysis()
        if position_changed:
            self._analysis_data.clear()
            self._update_callout()
            self._last_root_metrics = None
            self._candidate_list.clear()
            self._candidate_list.hide()
            self._analysis_summary.setText(self._t("Analysis not available for this move"))
            self._board.set_candidate_hints([])
            self._latest_ownership = ()
            self._show_ownership.setEnabled(False)
            self._board.set_ownership((), 0)
        else:
            self._refresh_candidate_hints()
        if self._markup_node is not self._controller.current_node:
            self._markup_node = self._controller.current_node
            self._select_markup_tool("")
        self._board.set_markup(self._controller.current_node.properties)
        self._board.set_game(self.game)
        self._refresh_estimate()
        self._sync_review_cursor()
        self._comment_editor.setPlainText(
            "\n".join(self._controller.current_node.values("C"))
        )
        self._refresh_tree()
        self._first_button.setEnabled(self._controller.session.can_undo)
        self._last_button.setEnabled(self._controller.session.can_advance)
        self._tree_undo_action.setEnabled(self._controller.can_undo_tree_edit)
        self._promote_action.setEnabled(self._controller.can_promote)
        self._delete_action.setEnabled(self._controller.session.can_undo)
        self._undo_button.setEnabled(self._controller.session.can_undo)
        self._redo_button.setEnabled(self._controller.session.can_advance)
        self._previous_button.setEnabled(self._controller.session.can_undo)
        self._populate_variations()
        self._next_button.setEnabled(self._controller.session.can_advance)
        if self.game.is_finished:
            self.statusBar().showMessage(self._t("Game ended after two passes"))
            self._toolbar_status.setText(self._t("Game ended after two passes"))
        else:
            color = self._t("Black" if self.game.to_play == BLACK else "White")
            self.statusBar().showMessage(self._t("{color} to play", color=color))
            self._toolbar_status.setText(self._t("{color} to play", color=color))
        self._capture_label.setText(
            self._t("Captured  Black: {black}   White: {white}", black=self.game.captures[BLACK], white=self.game.captures[WHITE])
        )
        if self._markup_actions.checkedAction().data():
            self._toolbar_status.setText(self._markup_actions.checkedAction().text())
