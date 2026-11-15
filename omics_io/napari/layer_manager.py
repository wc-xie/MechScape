"""
OmicsLayer Manager Widget

Custom layer manager dock panel for the MechScape napari plugin.
Displays the hierarchy of loaded OmicsLayer datasets → constituent napari
layers, colour-coded by omics type.  Integrates with LayerGroupManager for
atomic-transform group management.

Tree layout
-----------
Omics Datasets
  ├─ [AFM] sample_001   42 niches | 3 ch | PHYSICAL (μm)
  │    ├─ Channels: Young's Modulus, Adhesion, ...
  │    ├─ [IMG] sample_001_reference   ☑
  │    └─ [PTS] sample_001_niches      ☑
  └─ [ST] tumor_A       1000 niches | 5 ch | PIXEL (pixels)
       ├─ [IMG] tumor_reference        ☑
       └─ [PTS] tumor_spots            ☑
  (Other Napari Layers)
       └─ some_layer                   ☑

Layer Groups
  └─ registration_group_1  (3 layers)
       ├─ sample_001_reference
       └─ ...
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Set

from qtpy.QtCore import Qt, QTimer
from qtpy.QtGui import QColor, QFont
from qtpy.QtWidgets import (
    QAbstractItemView,
    QDockWidget,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QSlider,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .layer_group import LayerGroup, LayerGroupManager

# ── Dark palette ─────────────────────────────────────────────────────────────
_BG        = "#1F2228"   # widget / tree base
_BG_ALT    = "#232730"   # alternating row
_BG_HOVER  = "#2A2F3A"
_BG_SEL    = "#2E3D52"
_BORDER    = "#3A3D4A"
_BTN       = "#2A2D38"
_BTN_HOV   = "#353848"
_BTN_PRE   = "#1A1D26"
_TXT       = "#C4C7D4"   # primary text
_TXT_DIM   = "#5A5D6E"   # secondary / detail text
_TXT_HEAD  = "#8A8EA0"   # header label
_ACCENT    = "#4A6A9A"   # slider / focus ring

# Per-type dark background tints for dataset root rows
_TYPE_BG: Dict[str, str] = {
    "MechanomicsLayer":            "#2B1E10",
    "SpatialTranscriptomicsLayer": "#101A28",
    "SpatialMetabolomicsLayer":    "#101E10",
    "MultiplexIFLayer":            "#1E1228",
}

# Per-type label colour (readable on dark tint)
_TYPE_FG: Dict[str, str] = {
    "MechanomicsLayer":            "#D4894A",
    "SpatialTranscriptomicsLayer": "#5A8AC0",
    "SpatialMetabolomicsLayer":    "#6AAA6A",
    "MultiplexIFLayer":            "#9A6AAA",
}

_DARK_QSS = f"""
/* ── base ─────────────────────────────────────────────────────────────── */
QWidget {{
    background-color: {_BG};
    color: {_TXT};
    font-size: 12px;
}}

/* ── trees ────────────────────────────────────────────────────────────── */
QTreeWidget {{
    background-color: {_BG};
    alternate-background-color: {_BG_ALT};
    border: 1px solid {_BORDER};
    border-radius: 4px;
    outline: none;
}}
QTreeWidget::item {{
    padding: 2px 4px;
    border: none;
}}
QTreeWidget::item:hover {{
    background-color: {_BG_HOVER};
}}
QTreeWidget::item:selected {{
    background-color: {_BG_SEL};
    color: {_TXT};
}}
QTreeWidget::branch {{
    background-color: transparent;
}}
QHeaderView::section {{
    background-color: {_BG_ALT};
    color: {_TXT_HEAD};
    padding: 4px 6px;
    border: none;
    border-bottom: 1px solid {_BORDER};
    font-weight: bold;
    font-size: 11px;
    letter-spacing: 0.5px;
    text-transform: uppercase;
}}

/* ── toolbar & buttons ────────────────────────────────────────────────── */
QPushButton {{
    background-color: {_BTN};
    color: {_TXT};
    border: 1px solid {_BORDER};
    border-radius: 3px;
    padding: 3px 8px;
    font-size: 11px;
}}
QPushButton:hover {{
    background-color: {_BTN_HOV};
    border-color: {_ACCENT};
}}
QPushButton:pressed {{
    background-color: {_BTN_PRE};
}}

/* ── splitter ─────────────────────────────────────────────────────────── */
QSplitter::handle {{
    background-color: {_BORDER};
    height: 1px;
}}

/* ── opacity group box ────────────────────────────────────────────────── */
QGroupBox {{
    background-color: {_BG_ALT};
    border: 1px solid {_BORDER};
    border-radius: 4px;
    margin-top: 14px;
    padding: 4px 6px 4px 6px;
    font-size: 11px;
    color: {_TXT_HEAD};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 8px;
    top: 2px;
    color: {_TXT_HEAD};
}}

/* ── slider ───────────────────────────────────────────────────────────── */
QSlider::groove:horizontal {{
    background-color: {_BTN};
    border: 1px solid {_BORDER};
    height: 4px;
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background-color: {_ACCENT};
    border: none;
    width: 12px;
    height: 12px;
    margin: -4px 0;
    border-radius: 6px;
}}
QSlider::sub-page:horizontal {{
    background-color: {_ACCENT};
    border-radius: 2px;
}}

/* ── status label ─────────────────────────────────────────────────────── */
QLabel#statusLabel {{
    color: {_TXT_DIM};
    font-size: 10px;
    padding: 2px 4px;
    border-top: 1px solid {_BORDER};
}}
"""

_DISPLAY_NAMES: Dict[str, str] = {
    "MechanomicsLayer":            "AFM",
    "SpatialTranscriptomicsLayer": "ST",
    "SpatialMetabolomicsLayer":    "Metabolomics",
    "MultiplexIFLayer":            "MultiplexIF",
}

_LAYER_PREFIX: Dict[str, str] = {
    "image":  "IMG",
    "points": "PTS",
    "shapes": "SHP",
    "labels": "LBL",
}

# ── Custom QTreeWidgetItem data roles ────────────────────────────────────────
_ROLE_ITEM_TYPE   = Qt.UserRole + 1   # str tag (see below)
_ROLE_OMICS_LAYER = Qt.UserRole + 2   # SpatialOmicsLayer object
_ROLE_NAPARI_LAYER = Qt.UserRole + 3  # napari layer object
_ROLE_YAML_PATH   = Qt.UserRole + 4   # str path to source YAML
_ROLE_GROUP_NAME  = Qt.UserRole + 5   # str LayerGroup name

# _ROLE_ITEM_TYPE values
_IT_DATASET     = "dataset"
_IT_DETAIL      = "detail"
_IT_NAPLAYER    = "naplayer"
_IT_OTHER_ROOT  = "other_root"
_IT_OTHER       = "other"
_IT_GROUP       = "group"
_IT_GROUPMEMBER = "groupmember"


def _napari_layer_kind(layer: Any) -> str:
    cls = type(layer).__name__
    if "Image"  in cls: return "image"
    if "Points" in cls: return "points"
    if "Shapes" in cls: return "shapes"
    if "Labels" in cls: return "labels"
    return "other"


class OmicsLayerManagerWidget(QWidget):
    """
    Dock panel showing the OmicsLayer dataset hierarchy and layer groups.

    Parameters
    ----------
    viewer:
        Active napari Viewer instance.
    """

    def __init__(self, viewer: Any, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._viewer = viewer
        self._group_manager = LayerGroupManager(viewer)

        # Debounce viewer layer-list events into a single refresh
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(150)
        self._refresh_timer.timeout.connect(self._refresh_tree)

        # Guard against re-entrant item-change signals
        self._in_item_change = False

        self._build_ui()
        self._connect_viewer_events()
        self._refresh_tree()

    # ── UI construction ──────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(4)

        root.addWidget(self._build_toolbar())

        splitter = QSplitter(Qt.Vertical)
        self._dataset_tree = self._build_tree("Omics Datasets")
        self._group_tree   = self._build_tree("Layer Groups")
        splitter.addWidget(self._dataset_tree)
        splitter.addWidget(self._group_tree)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter)

        self._opacity_box = self._build_opacity_box()
        self._opacity_box.setVisible(False)
        root.addWidget(self._opacity_box)

        self._status = QLabel("No layers loaded")
        self._status.setObjectName("statusLabel")
        root.addWidget(self._status)

        self.setStyleSheet(_DARK_QSS)

    def _build_toolbar(self) -> QWidget:
        bar = QWidget()
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(3)

        def _btn(label: str, tip: str) -> QPushButton:
            b = QPushButton(label)
            b.setToolTip(tip)
            b.setFixedHeight(24)
            lay.addWidget(b)
            return b

        self._btn_refresh   = _btn("↺",      "Re-scan viewer for OmicsLayers")
        self._btn_refresh.clicked.connect(self._refresh_tree)

        _sep1 = QWidget(); _sep1.setFixedWidth(1)
        _sep1.setStyleSheet(f"background:{_BORDER};")
        lay.addWidget(_sep1)

        self._btn_new_group = _btn("＋ Group", "Create a LayerGroup from selected datasets / layers")
        self._btn_new_group.clicked.connect(self._create_group)

        self._btn_del_group = _btn("－ Group", "Remove the selected LayerGroup")
        self._btn_del_group.clicked.connect(self._delete_group)

        _sep2 = QWidget(); _sep2.setFixedWidth(1)
        _sep2.setStyleSheet(f"background:{_BORDER};")
        lay.addWidget(_sep2)

        self._btn_focus     = _btn("⌖ Focus", "Reset camera to selected dataset")
        self._btn_focus.clicked.connect(self._focus_selected)

        lay.addStretch()
        return bar

    def _build_tree(self, header: str) -> QTreeWidget:
        tree = QTreeWidget()
        tree.setHeaderLabel(header)
        tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        tree.setAlternatingRowColors(True)
        tree.setExpandsOnDoubleClick(True)
        tree.itemChanged.connect(self._on_item_changed)
        tree.itemSelectionChanged.connect(self._on_selection_changed)
        return tree

    def _build_opacity_box(self) -> QGroupBox:
        box = QGroupBox("Opacity")
        lay = QHBoxLayout(box)
        self._opacity_slider = QSlider(Qt.Horizontal)
        self._opacity_slider.setRange(0, 100)
        self._opacity_slider.setValue(100)
        self._opacity_value_label = QLabel("100 %")
        self._opacity_slider.valueChanged.connect(self._on_opacity_changed)
        lay.addWidget(self._opacity_slider)
        lay.addWidget(self._opacity_value_label)
        return box

    # ── Native layer-list replacement ────────────────────────────────────────

    def take_over_layer_list(self) -> None:
        """
        Hide napari's built-in layer list and move this widget into its place
        on the left side of the main window.

        Called by the npe2 factory via QTimer.singleShot(0, ...) so that the
        dock widget wrapping this widget already exists when we run.
        """
        qt_window = self._viewer.window._qt_window
        qt_viewer = getattr(qt_window, "_qt_viewer", None)

        # ── 1. Hide the native layer-list dock ──────────────────────────────
        native_list_dock = getattr(qt_viewer, "dockLayerList", None)
        if native_list_dock is not None:
            native_list_dock.setVisible(False)
        else:
            # Fallback: search by window title
            for dock in qt_window.findChildren(QDockWidget):
                if dock.windowTitle().lower().replace(" ", "") == "layerlist":
                    dock.setVisible(False)
                    break

        # ── 2. Find our own dock widget and move it to the left area ────────
        our_dock: Optional[QDockWidget] = None
        for dock in qt_window.findChildren(QDockWidget):
            if dock.widget() is self:
                our_dock = dock
                break

        if our_dock is not None:
            qt_window.addDockWidget(Qt.LeftDockWidgetArea, our_dock)
            our_dock.setVisible(True)

    # ── Viewer events ────────────────────────────────────────────────────────

    def _connect_viewer_events(self) -> None:
        try:
            self._viewer.layers.events.inserted.connect(self._schedule_refresh)
            self._viewer.layers.events.removed.connect(self._schedule_refresh)
            self._viewer.layers.events.reordered.connect(self._schedule_refresh)
        except Exception:
            pass

    def _schedule_refresh(self, _=None) -> None:
        self._refresh_timer.start()

    # ── Tree population ──────────────────────────────────────────────────────

    def _refresh_tree(self) -> None:
        for tree in (self._dataset_tree, self._group_tree):
            tree.blockSignals(True)
        try:
            self._populate_datasets()
            self._populate_groups()
            self._update_status()
        finally:
            for tree in (self._dataset_tree, self._group_tree):
                tree.blockSignals(False)

    # ── Dataset tree ─────────────────────────────────────────────────────────

    def _populate_datasets(self) -> None:
        self._dataset_tree.clear()

        # Bucket viewer layers by YAML source path
        datasets: Dict[str, Dict] = {}
        other: List[Any] = []

        for layer in self._viewer.layers:
            meta      = getattr(layer, "metadata", None) or {}
            omics     = meta.get("_omics_layer")
            yaml_path = meta.get("_omics_yaml_path", "")
            if omics is not None and yaml_path:
                entry = datasets.setdefault(
                    yaml_path, {"omics_layer": omics, "napari_layers": []}
                )
                entry["napari_layers"].append(layer)
            else:
                other.append(layer)

        for yaml_path, info in datasets.items():
            self._add_dataset_item(
                info["omics_layer"], yaml_path, info["napari_layers"]
            )

        if other:
            root = QTreeWidgetItem(self._dataset_tree, ["Other Napari Layers"])
            root.setData(0, _ROLE_ITEM_TYPE, _IT_OTHER_ROOT)
            root.setFlags(Qt.ItemIsEnabled)
            f = root.font(0); f.setItalic(True); root.setFont(0, f)
            root.setForeground(0, QColor(_TXT_DIM))
            for layer in other:
                root.addChild(self._make_naplayer_item(layer, _IT_OTHER))
            root.setExpanded(True)

        self._dataset_tree.expandAll()

    def _add_dataset_item(
        self,
        omics: Any,
        yaml_path: str,
        napari_layers: List[Any],
    ) -> None:
        type_name    = type(omics).__name__
        display_type = _DISPLAY_NAMES.get(type_name, type_name)
        sample_id    = omics.metadata.sample_id or "unknown"
        n_niches     = omics.get_niche_count()
        n_channels   = len(omics.get_channel_names())
        coord_space  = getattr(omics, "coordinate_space", None)
        space_str    = coord_space.value if coord_space else "unknown"
        unit_str     = getattr(omics, "unit", "")

        label   = f"[{display_type}]  {sample_id}"
        details = (
            f"{n_niches} niches  |  {n_channels} ch  |  "
            f"{space_str} ({unit_str})"
        )

        # ── Root item ──
        item = QTreeWidgetItem(self._dataset_tree, [label])
        item.setToolTip(0, f"{details}\nSource: {yaml_path}")
        item.setCheckState(0, Qt.Checked)
        item.setData(0, _ROLE_ITEM_TYPE,   _IT_DATASET)
        item.setData(0, _ROLE_OMICS_LAYER, omics)
        item.setData(0, _ROLE_YAML_PATH,   yaml_path)

        item.setBackground(0, QColor(_TYPE_BG.get(type_name, "#222530")))
        item.setForeground(0, QColor(_TYPE_FG.get(type_name, _TXT)))

        bold = item.font(0); bold.setBold(True); item.setFont(0, bold)

        # ── Detail sub-row ──
        detail_item = QTreeWidgetItem(item, [details])
        self._style_detail(detail_item)

        # ── Channel list sub-row ──
        ch_names = omics.get_channel_names()
        if ch_names:
            ch_item = QTreeWidgetItem(item, [f"Channels: {', '.join(ch_names)}"])
            self._style_detail(ch_item)

        # ── Napari layer child items ──
        for layer in napari_layers:
            item.addChild(self._make_naplayer_item(layer, _IT_NAPLAYER))

        item.setExpanded(True)

    def _style_detail(self, item: QTreeWidgetItem) -> None:
        item.setData(0, _ROLE_ITEM_TYPE, _IT_DETAIL)
        item.setFlags(Qt.ItemIsEnabled)
        f = item.font(0); f.setItalic(True)
        f.setPointSize(max(f.pointSize() - 1, 7))
        item.setFont(0, f)
        item.setForeground(0, QColor(_TXT_DIM))

    def _make_naplayer_item(self, layer: Any, item_type: str) -> QTreeWidgetItem:
        kind   = _napari_layer_kind(layer)
        prefix = _LAYER_PREFIX.get(kind, "???")
        item   = QTreeWidgetItem([f"[{prefix}]  {layer.name}"])
        item.setData(0, _ROLE_ITEM_TYPE,    item_type)
        item.setData(0, _ROLE_NAPARI_LAYER, layer)
        visible = getattr(layer, "visible", True)
        item.setCheckState(0, Qt.Checked if visible else Qt.Unchecked)
        return item

    # ── Group tree ───────────────────────────────────────────────────────────

    def _populate_groups(self) -> None:
        self._group_tree.clear()

        if not self._group_manager.groups:
            ph = QTreeWidgetItem(
                self._group_tree,
                ["No groups yet.  Select layers then use  ＋ Group."],
            )
            ph.setFlags(Qt.ItemIsEnabled)
            ph.setForeground(0, QColor(_TXT_DIM))
            return

        for name, group in self._group_manager.groups.items():
            gi = QTreeWidgetItem(
                self._group_tree, [f"{name}  ({len(group)} layers)"]
            )
            gi.setData(0, _ROLE_ITEM_TYPE,  _IT_GROUP)
            gi.setData(0, _ROLE_GROUP_NAME, name)
            gi.setCheckState(0, Qt.Checked)

            f = gi.font(0); f.setBold(True); gi.setFont(0, f)

            for layer in group.layers:
                mi = QTreeWidgetItem(gi, [f"  {layer.name}"])
                mi.setData(0, _ROLE_ITEM_TYPE,    _IT_GROUPMEMBER)
                mi.setData(0, _ROLE_NAPARI_LAYER,  layer)
                mi.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)

            gi.setExpanded(True)

    # ── Status ───────────────────────────────────────────────────────────────

    def _update_status(self) -> None:
        seen: Set[str] = set()
        n_omics = n_other = 0
        for layer in self._viewer.layers:
            meta = getattr(layer, "metadata", None) or {}
            p    = meta.get("_omics_yaml_path", "")
            if p and p not in seen:
                n_omics += 1; seen.add(p)
            elif not p:
                n_other += 1

        n_groups = len(self._group_manager.groups)
        parts = []
        if n_omics:  parts.append(f"{n_omics} dataset(s)")
        if n_other:  parts.append(f"{n_other} other layer(s)")
        if n_groups: parts.append(f"{n_groups} group(s)")
        self._status.setText("  |  ".join(parts) if parts else "No layers loaded")

    # ── Item-change handler (checkboxes → visibility) ─────────────────────────

    def _on_item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if column != 0 or self._in_item_change:
            return

        item_type = item.data(0, _ROLE_ITEM_TYPE)
        checked   = item.checkState(0) == Qt.Checked

        self._in_item_change = True
        try:
            if item_type == _IT_DATASET:
                # Propagate to all child napari-layer items
                yaml_path = item.data(0, _ROLE_YAML_PATH)
                for i in range(item.childCount()):
                    child = item.child(i)
                    nap   = child.data(0, _ROLE_NAPARI_LAYER)
                    if nap is not None:
                        nap.visible = checked
                        child.setCheckState(
                            0, Qt.Checked if checked else Qt.Unchecked
                        )

            elif item_type in (_IT_NAPLAYER, _IT_OTHER):
                nap = item.data(0, _ROLE_NAPARI_LAYER)
                if nap is not None:
                    nap.visible = checked
                # Sync parent dataset checkbox to reflect child state
                parent = item.parent()
                if parent and parent.data(0, _ROLE_ITEM_TYPE) == _IT_DATASET:
                    self._sync_parent_check(parent)

            elif item_type == _IT_GROUP:
                name  = item.data(0, _ROLE_GROUP_NAME)
                group = self._group_manager.get_group(name)
                if group:
                    group.set_visible(checked)

        finally:
            self._in_item_change = False

    def _sync_parent_check(self, parent: QTreeWidgetItem) -> None:
        """Set parent checkbox to tri-state based on children visibility."""
        states = set()
        for i in range(parent.childCount()):
            child = parent.child(i)
            if child.data(0, _ROLE_NAPARI_LAYER) is not None:
                states.add(child.checkState(0))
        if not states:
            return
        if len(states) == 1:
            parent.setCheckState(0, next(iter(states)))
        else:
            parent.setCheckState(0, Qt.PartiallyChecked)

    # ── Selection handler (opacity panel) ────────────────────────────────────

    def _on_selection_changed(self) -> None:
        relevant = [
            it for it in (
                self._dataset_tree.selectedItems()
                + self._group_tree.selectedItems()
            )
            if it.data(0, _ROLE_ITEM_TYPE) in (
                _IT_DATASET, _IT_NAPLAYER, _IT_OTHER, _IT_GROUP
            )
        ]
        self._opacity_box.setVisible(bool(relevant))

        if len(relevant) == 1:
            it  = relevant[0]
            nap = it.data(0, _ROLE_NAPARI_LAYER)
            if nap and hasattr(nap, "opacity"):
                self._opacity_slider.blockSignals(True)
                self._opacity_slider.setValue(int(round(nap.opacity * 100)))
                self._opacity_slider.blockSignals(False)

    # ── Opacity slider ───────────────────────────────────────────────────────

    def _on_opacity_changed(self, value: int) -> None:
        opacity = value / 100.0
        self._opacity_value_label.setText(f"{value} %")

        selected = (
            self._dataset_tree.selectedItems()
            + self._group_tree.selectedItems()
        )
        for item in selected:
            item_type = item.data(0, _ROLE_ITEM_TYPE)

            if item_type == _IT_DATASET:
                yaml_path = item.data(0, _ROLE_YAML_PATH)
                for layer in self._viewer.layers:
                    meta = getattr(layer, "metadata", None) or {}
                    if meta.get("_omics_yaml_path") == yaml_path:
                        if hasattr(layer, "opacity"):
                            layer.opacity = opacity

            elif item_type in (_IT_NAPLAYER, _IT_OTHER):
                nap = item.data(0, _ROLE_NAPARI_LAYER)
                if nap and hasattr(nap, "opacity"):
                    nap.opacity = opacity

            elif item_type == _IT_GROUP:
                name  = item.data(0, _ROLE_GROUP_NAME)
                group = self._group_manager.get_group(name)
                if group:
                    group.set_opacity(opacity)

    # ── Toolbar actions ──────────────────────────────────────────────────────

    def _create_group(self) -> None:
        """Create a LayerGroup from all napari layers of selected datasets/layers."""
        layers = self._selected_napari_layers()
        if not layers:
            QMessageBox.information(
                self,
                "Create Group",
                "Select at least one dataset or napari layer in the tree first.",
            )
            return

        name, ok = QInputDialog.getText(self, "New Layer Group", "Group name:")
        if not ok or not name.strip():
            return
        name = name.strip()

        try:
            group = self._group_manager.create_group(name)
        except ValueError as exc:
            QMessageBox.warning(self, "Create Group", str(exc))
            return

        for layer in layers:
            group.add_layer(layer)
        group.enable_bindings()
        self._refresh_tree()

    def _delete_group(self) -> None:
        """Remove selected LayerGroup(s)."""
        items = [
            it for it in self._group_tree.selectedItems()
            if it.data(0, _ROLE_ITEM_TYPE) == _IT_GROUP
        ]
        if not items:
            QMessageBox.information(
                self, "Delete Group",
                "Select a group in the Layer Groups panel first.",
            )
            return
        for it in items:
            self._group_manager.remove_group(it.data(0, _ROLE_GROUP_NAME))
        self._refresh_tree()

    def _focus_selected(self) -> None:
        """Reset viewer camera so all selected dataset layers are visible."""
        selected_items = self._dataset_tree.selectedItems()
        yaml_paths = {
            it.data(0, _ROLE_YAML_PATH)
            for it in selected_items
            if it.data(0, _ROLE_ITEM_TYPE) == _IT_DATASET
        }

        target_layers: List[Any] = []
        if yaml_paths:
            for layer in self._viewer.layers:
                meta = getattr(layer, "metadata", None) or {}
                if meta.get("_omics_yaml_path") in yaml_paths:
                    target_layers.append(layer)
        else:
            target_layers = self._selected_napari_layers()

        if target_layers:
            try:
                self._viewer.reset_view()
            except Exception:
                pass

    # ── Helpers ──────────────────────────────────────────────────────────────

    def _selected_napari_layers(self) -> List[Any]:
        """Return deduplicated napari layer objects from dataset-tree selection."""
        layers: List[Any] = []
        seen: Set[int] = set()

        for item in self._dataset_tree.selectedItems():
            item_type = item.data(0, _ROLE_ITEM_TYPE)

            if item_type == _IT_DATASET:
                yaml_path = item.data(0, _ROLE_YAML_PATH)
                for layer in self._viewer.layers:
                    meta = getattr(layer, "metadata", None) or {}
                    if (
                        meta.get("_omics_yaml_path") == yaml_path
                        and id(layer) not in seen
                    ):
                        layers.append(layer)
                        seen.add(id(layer))

            elif item_type in (_IT_NAPLAYER, _IT_OTHER):
                nap = item.data(0, _ROLE_NAPARI_LAYER)
                if nap is not None and id(nap) not in seen:
                    layers.append(nap)
                    seen.add(id(nap))

        return layers
