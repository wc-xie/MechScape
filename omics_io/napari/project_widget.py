"""
MechScape Project Widget

Dark-themed napari dock panel for managing a .mechscape.yaml project.
Layout: Toolbar → Samples tree → Workflow steps → Export section → status bar.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from qtpy.QtCore import Qt, QTimer
from qtpy.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

# Re-use dark palette from layer_manager
from omics_io.napari.layer_manager import (
    _ACCENT,
    _BG,
    _BG_ALT,
    _BG_HOVER,
    _BG_SEL,
    _BORDER,
    _BTN,
    _BTN_HOV,
    _TXT,
    _TXT_DIM,
    _TXT_HEAD,
    _DARK_QSS,
)

# Status icon map
_STEP_ICONS = {
    "pending": "○",
    "running": "◐",
    "done": "●",
    "failed": "✗",
    "skipped": "—",
}


class ProjectWidget(QWidget):
    """
    Dock panel for MechScapeProject management.

    Sections (top to bottom):
      1. Toolbar  — Open / New / Save / project name label
      2. Samples  — QTreeWidget showing samples → layers
      3. Workflow — scrollable list of step rows with Run / Skip buttons
      4. Export   — output dir, format checkboxes, Export button
      5. Status   — one-line status label
    """

    def __init__(self, viewer: Any = None) -> None:
        super().__init__()
        self.viewer = viewer
        self._project: Optional[Any] = None  # MechScapeProject | None
        self._step_widgets: Dict[str, QWidget] = {}

        self.setStyleSheet(_DARK_QSS)
        self.setMinimumWidth(280)
        self._build_ui()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout()
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(4)
        self.setLayout(root)

        root.addWidget(self._build_toolbar())
        root.addWidget(self._build_samples_section())
        root.addWidget(self._build_workflow_section())
        root.addWidget(self._build_export_section())

        self._status_label = QLabel("No project loaded.")
        self._status_label.setStyleSheet(f"color: {_TXT_DIM}; font-size: 10px;")
        self._status_label.setWordWrap(True)
        root.addWidget(self._status_label)

    def _build_toolbar(self) -> QWidget:
        bar = QWidget()
        bar.setStyleSheet(f"background: {_BG};")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        for label, slot in [
            ("📂 Open", self._on_open),
            ("＋ New", self._on_new),
            ("💾 Save", self._on_save),
        ]:
            btn = QPushButton(label)
            btn.setFixedHeight(24)
            btn.setStyleSheet(
                f"QPushButton{{background:{_BTN};color:{_TXT};border:1px solid {_BORDER};"
                f"border-radius:3px;padding:0 6px;font-size:11px;}}"
                f"QPushButton:hover{{background:{_BTN_HOV};}}"
            )
            btn.clicked.connect(slot)
            layout.addWidget(btn)

        self._project_name_label = QLabel("(no project)")
        self._project_name_label.setStyleSheet(
            f"color: {_TXT_HEAD}; font-size: 11px; font-style: italic;"
        )
        self._project_name_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        layout.addWidget(self._project_name_label)

        return bar

    def _build_samples_section(self) -> QGroupBox:
        box = QGroupBox("SAMPLES")
        box.setStyleSheet(
            f"QGroupBox{{color:{_TXT_HEAD};border:1px solid {_BORDER};"
            f"border-radius:4px;margin-top:8px;padding-top:4px;}}"
            f"QGroupBox::title{{subcontrol-origin:margin;left:8px;color:{_TXT_HEAD};}}"
        )
        layout = QVBoxLayout(box)
        layout.setContentsMargins(4, 8, 4, 4)
        layout.setSpacing(4)

        self._samples_tree = QTreeWidget()
        self._samples_tree.setHeaderHidden(True)
        self._samples_tree.setStyleSheet(
            f"QTreeWidget{{background:{_BG};color:{_TXT};border:none;}}"
            f"QTreeWidget::item:selected{{background:{_BG_SEL};}}"
            f"QTreeWidget::item:hover{{background:{_BG_HOVER};}}"
        )
        self._samples_tree.setAlternatingRowColors(True)
        layout.addWidget(self._samples_tree)

        load_btn = QPushButton("Load All Layers")
        load_btn.setFixedHeight(22)
        load_btn.setStyleSheet(
            f"QPushButton{{background:{_BTN};color:{_TXT};border:1px solid {_BORDER};"
            f"border-radius:3px;font-size:11px;}}"
            f"QPushButton:hover{{background:{_BTN_HOV};}}"
        )
        load_btn.clicked.connect(self._on_load_all_layers)
        layout.addWidget(load_btn)

        return box

    def _build_workflow_section(self) -> QGroupBox:
        box = QGroupBox("WORKFLOW")
        box.setStyleSheet(
            f"QGroupBox{{color:{_TXT_HEAD};border:1px solid {_BORDER};"
            f"border-radius:4px;margin-top:8px;padding-top:4px;}}"
            f"QGroupBox::title{{subcontrol-origin:margin;left:8px;color:{_TXT_HEAD};}}"
        )
        layout = QVBoxLayout(box)
        layout.setContentsMargins(4, 8, 4, 4)
        layout.setSpacing(4)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet(
            f"QScrollArea{{background:{_BG};border:none;}}"
            f"QScrollBar:vertical{{background:{_BG};width:8px;}}"
            f"QScrollBar::handle:vertical{{background:{_BORDER};border-radius:4px;}}"
        )
        self._workflow_container = QWidget()
        self._workflow_container.setStyleSheet(f"background:{_BG};")
        self._workflow_layout = QVBoxLayout(self._workflow_container)
        self._workflow_layout.setContentsMargins(0, 0, 0, 0)
        self._workflow_layout.setSpacing(2)
        self._workflow_layout.addStretch()
        scroll.setWidget(self._workflow_container)
        scroll.setMinimumHeight(120)
        layout.addWidget(scroll)

        run_all_btn = QPushButton("▶ Run All Pending")
        run_all_btn.setFixedHeight(24)
        run_all_btn.setStyleSheet(
            f"QPushButton{{background:{_ACCENT};color:#FFFFFF;border:none;"
            f"border-radius:3px;font-size:11px;}}"
            f"QPushButton:hover{{background:#5A7AAA;}}"
            f"QPushButton:disabled{{background:{_BTN};color:{_TXT_DIM};}}"
        )
        run_all_btn.clicked.connect(self._on_run_all)
        layout.addWidget(run_all_btn)
        self._run_all_btn = run_all_btn

        return box

    def _build_export_section(self) -> QGroupBox:
        box = QGroupBox("EXPORT")
        box.setStyleSheet(
            f"QGroupBox{{color:{_TXT_HEAD};border:1px solid {_BORDER};"
            f"border-radius:4px;margin-top:8px;padding-top:4px;}}"
            f"QGroupBox::title{{subcontrol-origin:margin;left:8px;color:{_TXT_HEAD};}}"
        )
        layout = QVBoxLayout(box)
        layout.setContentsMargins(4, 8, 4, 4)
        layout.setSpacing(4)

        # Output directory row
        dir_row = QWidget()
        dir_layout = QHBoxLayout(dir_row)
        dir_layout.setContentsMargins(0, 0, 0, 0)
        dir_layout.setSpacing(4)
        dir_label = QLabel("Dir:")
        dir_label.setStyleSheet(f"color:{_TXT_DIM}; font-size:11px;")
        self._output_dir_edit = QLineEdit("outputs/")
        self._output_dir_edit.setStyleSheet(
            f"QLineEdit{{background:{_BG_ALT};color:{_TXT};border:1px solid {_BORDER};"
            f"border-radius:3px;padding:2px 4px;font-size:11px;}}"
        )
        browse_btn = QPushButton("···")
        browse_btn.setFixedWidth(28)
        browse_btn.setFixedHeight(22)
        browse_btn.setStyleSheet(
            f"QPushButton{{background:{_BTN};color:{_TXT};border:1px solid {_BORDER};"
            f"border-radius:3px;font-size:11px;}}"
            f"QPushButton:hover{{background:{_BTN_HOV};}}"
        )
        browse_btn.clicked.connect(self._on_browse_output)
        dir_layout.addWidget(dir_label)
        dir_layout.addWidget(self._output_dir_edit)
        dir_layout.addWidget(browse_btn)
        layout.addWidget(dir_row)

        # Format checkboxes
        fmt_row = QWidget()
        fmt_layout = QHBoxLayout(fmt_row)
        fmt_layout.setContentsMargins(0, 0, 0, 0)
        fmt_layout.setSpacing(8)
        self._fmt_yaml = QCheckBox("YAML")
        self._fmt_csv = QCheckBox("CSV")
        self._fmt_json = QCheckBox("JSON")
        for cb in (self._fmt_yaml, self._fmt_csv, self._fmt_json):
            cb.setChecked(True)
            cb.setStyleSheet(f"QCheckBox{{color:{_TXT};font-size:11px;}}")
            fmt_layout.addWidget(cb)
        fmt_layout.addStretch()
        layout.addWidget(fmt_row)

        # Export button
        export_btn = QPushButton("↓ Export Results")
        export_btn.setFixedHeight(24)
        export_btn.setStyleSheet(
            f"QPushButton{{background:{_BTN};color:{_TXT};border:1px solid {_BORDER};"
            f"border-radius:3px;font-size:11px;}}"
            f"QPushButton:hover{{background:{_BTN_HOV};}}"
            f"QPushButton:disabled{{color:{_TXT_DIM};}}"
        )
        export_btn.clicked.connect(self._on_export)
        layout.addWidget(export_btn)
        self._export_btn = export_btn

        return box

    # ------------------------------------------------------------------
    # Refresh
    # ------------------------------------------------------------------

    def _refresh(self) -> None:
        """Rebuild the Samples tree and Workflow step rows from the current project."""
        self._refresh_samples()
        self._refresh_workflow()
        if self._project:
            self._project_name_label.setText(self._project.name)
            self._output_dir_edit.setText(str(self._project.output_dir))
        else:
            self._project_name_label.setText("(no project)")

    def _refresh_samples(self) -> None:
        self._samples_tree.clear()
        if self._project is None:
            return

        for sample in self._project.samples:
            sample_item = QTreeWidgetItem([f"{sample.id}  {sample.label}  [{sample.group}]"])
            sample_item.setForeground(0, __import__("qtpy.QtGui", fromlist=["QColor"]).QColor(_TXT))
            for pl in sample.layers:
                status = "● loaded" if pl.is_loaded() else "○ not loaded"
                child = QTreeWidgetItem([f"[{pl.type}]  {pl.path.stem}  {status}"])
                child.setForeground(0, __import__("qtpy.QtGui", fromlist=["QColor"]).QColor(
                    _TXT if pl.is_loaded() else _TXT_DIM
                ))
                sample_item.addChild(child)
            self._samples_tree.addTopLevelItem(sample_item)
            sample_item.setExpanded(True)

    def _refresh_workflow(self) -> None:
        # Clear existing step widgets
        for w in self._step_widgets.values():
            self._workflow_layout.removeWidget(w)
            w.deleteLater()
        self._step_widgets.clear()

        # Remove stretch, re-add after
        stretch_item = self._workflow_layout.takeAt(self._workflow_layout.count() - 1)

        if self._project is not None:
            completed = self._project.get_completed_step_ids()
            for step in self._project.steps:
                row = self._build_step_row(step, completed)
                self._workflow_layout.addWidget(row)
                self._step_widgets[step.id] = row

        self._workflow_layout.addStretch()

        # Enable Run All only when there are pending steps
        has_pending = bool(
            self._project and self._project.get_pending_steps()
        )
        self._run_all_btn.setEnabled(has_pending)

    def _build_step_row(self, step: Any, completed: set) -> QWidget:
        from omics_io.project.project import StepStatus

        row = QWidget()
        row.setStyleSheet(
            f"QWidget{{background:{_BG_ALT};border:1px solid {_BORDER};"
            f"border-radius:3px;margin:1px;}}"
        )
        layout = QHBoxLayout(row)
        layout.setContentsMargins(6, 3, 6, 3)
        layout.setSpacing(6)

        icon = _STEP_ICONS.get(step.status.value, "○")
        icon_label = QLabel(icon)
        icon_label.setStyleSheet(f"color:{_ACCENT};font-size:13px;background:transparent;border:none;")
        layout.addWidget(icon_label)

        info = QLabel(f"{step.id}  <span style='color:{_TXT_DIM}'>{step.method or step.type}</span>")
        info.setTextFormat(Qt.RichText)
        info.setStyleSheet(f"color:{_TXT};font-size:11px;background:transparent;border:none;")
        info.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        layout.addWidget(info)

        is_ready = step.is_ready(completed)
        is_pending = step.status == StepStatus.PENDING
        is_running = step.status == StepStatus.RUNNING

        if is_running:
            done_btn = QPushButton("Mark Done")
            done_btn.setFixedHeight(20)
            done_btn.setStyleSheet(
                f"QPushButton{{background:{_ACCENT};color:#FFF;border:none;"
                f"border-radius:3px;font-size:10px;padding:0 6px;}}"
                f"QPushButton:hover{{background:#5A7AAA;}}"
            )
            done_btn.clicked.connect(lambda _=False, sid=step.id: self._on_mark_done(sid))
            layout.addWidget(done_btn)
        elif is_pending:
            run_btn = QPushButton("Run")
            run_btn.setFixedHeight(20)
            run_btn.setEnabled(is_ready)
            run_btn.setStyleSheet(
                f"QPushButton{{background:{_BTN};color:{_TXT};border:1px solid {_BORDER};"
                f"border-radius:3px;font-size:10px;padding:0 6px;}}"
                f"QPushButton:hover{{background:{_BTN_HOV};}}"
                f"QPushButton:disabled{{color:{_TXT_DIM};}}"
            )
            run_btn.clicked.connect(lambda _=False, sid=step.id: self._on_run_step(sid))
            layout.addWidget(run_btn)

            skip_btn = QPushButton("Skip")
            skip_btn.setFixedHeight(20)
            skip_btn.setStyleSheet(
                f"QPushButton{{background:{_BTN};color:{_TXT_DIM};border:1px solid {_BORDER};"
                f"border-radius:3px;font-size:10px;padding:0 4px;}}"
                f"QPushButton:hover{{background:{_BTN_HOV};}}"
            )
            skip_btn.clicked.connect(lambda _=False, sid=step.id: self._on_skip_step(sid))
            layout.addWidget(skip_btn)

            if not is_ready:
                missing = [d for d in step.depends_on if d not in completed]
                tip = QLabel(f"needs {', '.join(missing)}")
                tip.setStyleSheet(
                    f"color:{_TXT_DIM};font-size:9px;background:transparent;border:none;"
                )
                layout.addWidget(tip)

        return row

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    def _on_open(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open MechScape Project",
            str(Path.home()),
            "MechScape Project (*.mechscape.yaml *.yaml *.yml)",
        )
        if not path:
            return
        try:
            from omics_io.project import MechScapeProject
            self._project = MechScapeProject.load(Path(path))
            self._refresh()
            self._set_status(f"Opened: {Path(path).name}")
        except Exception as exc:
            self._set_status(f"Error opening project: {exc}", error=True)

    def _on_new(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Create MechScape Project",
            str(Path.home() / "new_project.mechscape.yaml"),
            "MechScape Project (*.mechscape.yaml)",
        )
        if not path:
            return
        try:
            from omics_io.project import MechScapeProject
            name = Path(path).stem.replace("_", " ").replace(".mechscape", "")
            self._project = MechScapeProject.create_new(Path(path), name=name)
            self._refresh()
            self._set_status(f"Created: {Path(path).name}")
        except Exception as exc:
            self._set_status(f"Error creating project: {exc}", error=True)

    def _on_save(self) -> None:
        if self._project is None:
            self._set_status("No project loaded.", error=True)
            return
        try:
            self._project.save()
            self._set_status(f"Saved: {self._project.path.name}")
        except Exception as exc:
            self._set_status(f"Save failed: {exc}", error=True)

    def _on_load_all_layers(self) -> None:
        if self._project is None:
            return
        try:
            self._project.load_all_layers()
            # Add loaded layers to the napari viewer if available
            if self.viewer is not None:
                for sample in self._project.samples:
                    for pl in sample.layers:
                        if not pl.is_loaded():
                            continue
                        try:
                            layer_specs = pl._loaded.to_napari_layers()
                            for data, kwargs, layer_type in layer_specs:
                                kwargs.setdefault("metadata", {})
                                kwargs["metadata"]["_omics_layer"] = pl._loaded
                                kwargs["metadata"]["_omics_yaml_path"] = str(
                                    self._project.project_dir / pl.path
                                )
                                add_fn = getattr(self.viewer, f"add_{layer_type}", None)
                                if add_fn:
                                    add_fn(data, **kwargs)
                        except Exception as exc:
                            print(f"[MechScape] Could not add {pl.type} to viewer: {exc}")
            self._refresh()
            self._set_status("All layers loaded.")
        except Exception as exc:
            self._set_status(f"Load failed: {exc}", error=True)

    def _on_run_step(self, step_id: str) -> None:
        if self._project is None:
            return
        try:
            from omics_io.project import WorkflowEngine
            engine = WorkflowEngine(
                self._project,
                viewer=self.viewer,
                interactive=(self.viewer is not None),
            )
            result = engine.run_step(step_id)
            self._refresh()
            self._set_status(f"Step '{step_id}': {result.status.value}")
        except Exception as exc:
            self._set_status(f"Step failed: {exc}", error=True)

    def _on_skip_step(self, step_id: str) -> None:
        if self._project is None:
            return
        try:
            from omics_io.project import WorkflowEngine
            engine = WorkflowEngine(self._project)
            engine.skip_step(step_id)
            self._refresh()
            self._set_status(f"Step '{step_id}' skipped.")
        except Exception as exc:
            self._set_status(f"Skip failed: {exc}", error=True)

    def _on_mark_done(self, step_id: str) -> None:
        if self._project is None:
            return
        try:
            from omics_io.project.project import StepStatus
            self._project.mark_step(step_id, StepStatus.DONE)
            self._refresh()
            self._set_status(f"Step '{step_id}' marked done.")
        except Exception as exc:
            self._set_status(f"Error: {exc}", error=True)

    def _on_run_all(self) -> None:
        if self._project is None:
            return
        try:
            from omics_io.project import WorkflowEngine
            engine = WorkflowEngine(
                self._project,
                viewer=self.viewer,
                interactive=(self.viewer is not None),
            )
            results = engine.run_all_pending()
            self._refresh()
            n_done = sum(1 for r in results.values() if r.status.value == "done")
            n_skip = sum(1 for r in results.values() if r.status.value == "skipped")
            self._set_status(f"Ran {len(results)} steps: {n_done} done, {n_skip} skipped.")
        except Exception as exc:
            self._set_status(f"Run all failed: {exc}", error=True)

    def _on_browse_output(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "Select Output Directory")
        if directory:
            self._output_dir_edit.setText(directory)
            if self._project:
                self._project.output_dir = Path(directory)

    def _on_export(self) -> None:
        if self._project is None:
            self._set_status("No project loaded.", error=True)
            return
        formats: List[str] = []
        if self._fmt_yaml.isChecked():
            formats.append("yaml")
        if self._fmt_csv.isChecked():
            formats.append("csv")
        if self._fmt_json.isChecked():
            formats.append("json")

        out_dir_text = self._output_dir_edit.text().strip()
        if out_dir_text:
            self._project.output_dir = Path(out_dir_text)

        try:
            from omics_io.project import ProjectExporter
            exporter = ProjectExporter(self._project)
            exports = exporter.export_all(formats=formats)
            total = sum(len(v) for v in exports.values())
            self._set_status(f"Exported {total} file(s).")
        except Exception as exc:
            self._set_status(f"Export failed: {exc}", error=True)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _set_status(self, message: str, error: bool = False) -> None:
        color = "#C04040" if error else _TXT_DIM
        self._status_label.setStyleSheet(f"color:{color};font-size:10px;")
        self._status_label.setText(message)
