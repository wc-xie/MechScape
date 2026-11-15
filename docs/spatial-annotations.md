# Spatial annotations

The Annotations toolbar button opens the spatial annotation manager in Explore.
It is available on the shared mechanomics/microscopy/ST/MSI DeckGL canvas and on
the separate ST/MSI source canvas.

## Drawing And Editing

- Point: click the map to place a named point.
- Rectangle: drag opposite corners of a region.
- Polygon: click vertices, then use Finish polygon, Enter, or double-click.
- Name, notes, color, and modality scope are editable before Save.
- Reopen an annotation to drag a vertex or move the entire ROI with its center
  handle. Arrow keys nudge a focused handle by one display pixel; Shift uses ten
  pixels and Alt/Option uses one tenth of a pixel.
- Escape or Cancel discards the draft without changing the saved annotation.
- Lock prevents geometry/metadata edits until unlocked. Visibility is independent.
- Undo and redo apply to saved annotation edits in the current view session.
  Reloading resets that session's undo history, not the saved annotations.
- The footer's selection icon selects the loaded mechanomics niches inside an
  ROI, feeding the existing linked table, plots, QC, and group workflows.

## Coordinate And Modality Semantics

Annotations use data coordinates, never screen coordinates. They stay aligned
while zooming, panning, or resizing the view. Main-view regions are anchored to
the current stage or registered-tissue frame. A modality scope associates the
annotation with all modalities in that frame or with selected layers; it does
not alter the underlying measurements or image pixels.

Source-space ST/MSI annotations have a separate `source:<layer-id>` frame. They
are not shown as if aligned to the tissue. Automatic transfer of source ROIs
through affine/TPS registration is not implemented. Regions drawn on the shared
map stay anchored to that map frame if a modality's registration is changed.

ROI counts and highlighting refer to loaded observations in that view, not a
claim that the full dataset has been queried. Source views show their own spots;
the shared view links mechanomics niches and visible registered spot overlays.
Image layers can be scoped and annotated geometrically, without fabricating
cell/spot identifiers for image pixels.

## Persistence And Exchange

Annotations live in the project workspace and are included in complete and
compact snapshots. The API uses a revision number and project lock to reject
stale writes from another view instead of silently overwriting them. Reload
annotations after a conflict; the failed draft remains available until discarded.
Read-only snapshots permit inspection and export but not edits.

GeoJSON export contains saved annotations in the active frame, with layer IDs,
notes, visibility, and lock metadata in feature properties. Coordinates are local
scientific coordinates identified by `frame`, not WGS84 longitude/latitude.
Existing server-generated figure exports are unchanged; they do not incorporate
the browser annotation overlay.

Use an annotation-enabled renderer and sidecar together. Older desktop builds
do not expose these tools and may discard newer workspace fields when saving.
The desktop bundle must be rebuilt before opening annotation-edited projects
there. The development preview uses a copied validation dataset.
