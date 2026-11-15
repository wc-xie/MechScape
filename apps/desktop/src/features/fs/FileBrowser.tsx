import { useEffect, useState } from "react";
import { api, FsEntry, FsListing } from "../../api/client";

export type PickMode = "project" | "store" | "folder" | "snapshot" | "microscopy" | "csv";

const ICON: Record<string, string> = {
  dir: "📁",
  sample_project: "📁",
  zarr_store: "🗄️",
  tiling: "🧩",
  omicslayer_yaml: "📄",
  project_yaml: "📝",
  yaml: "📄",
  snapshot: "◫",
  microscopy_image: "▧",
  file: "·",
};

const TITLE: Record<PickMode, string> = {
  project: "Choose a project.yaml (or a sample folder to set one up)",
  store: "Open a sample project or .mscape.zarr store",
  folder: "Choose a folder",
  snapshot: "Choose a .mscape snapshot",
  microscopy: "Choose an SVS or OME-TIFF image",
  csv: "Choose a SCiLS coordinate CSV",
};

/** Is this entry a valid final pick for the mode? */
function pickable(e: FsEntry, mode: PickMode): boolean {
  if (mode === "store") return e.kind === "zarr_store" || e.kind === "sample_project" || e.kind === "project_yaml";
  if (mode === "snapshot") return e.kind === "snapshot";
  if (mode === "microscopy") return e.kind === "microscopy_image";
  if (mode === "folder") return e.is_dir;
  if (mode === "csv") return !e.is_dir && e.path.toLowerCase().endsWith(".csv");
  return e.kind === "project_yaml" || e.kind === "yaml" || e.kind === "omicslayer_yaml";
}

export function FileBrowser({
  mode,
  onPick,
  onClose,
}: {
  mode: PickMode;
  onPick: (path: string, entry?: FsEntry) => void;
  onClose: () => void;
}) {
  const [listing, setListing] = useState<FsListing | null>(null);
  const [roots, setRoots] = useState<{ name: string; path: string }[]>([]);
  const [error, setError] = useState("");

  const go = async (path: string) => {
    setError("");
    try {
      setListing(await api.fsList(path));
    } catch (e) {
      setError(String(e));
    }
  };

  useEffect(() => {
    api.fsRoots().then((r) => {
      setRoots(r.roots);
      go(r.roots[0]?.path ?? "/");
    }).catch(cause => setError(String(cause)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const isSample =
    !!listing?.entries.some((e) => e.kind === "omicslayer_yaml" || e.kind === "tiling");

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <div className="row" style={{ justifyContent: "space-between" }}>
          <strong>{TITLE[mode]}</strong>
          <button className="ghost" onClick={onClose}>✕</button>
        </div>

        <div className="row" style={{ gap: 4, flexWrap: "wrap", margin: "8px 0" }}>
          {roots.map((r) => (
            <button key={r.path} className="ghost" style={{ fontSize: 11, padding: "2px 8px" }} onClick={() => go(r.path)}>
              {r.name}
            </button>
          ))}
        </div>

        <div className="crumbs">
          {listing?.parent && (
            <button className="ghost" style={{ padding: "2px 8px" }} onClick={() => go(listing.parent!)}>
              ↑ up
            </button>
          )}
          <span className="muted" style={{ marginLeft: 6, wordBreak: "break-all" }}>{listing?.path}</span>
        </div>

        {error && <p className="err">{error}</p>}
        {!listing && !error && <p className="muted" role="status">Loading folders...</p>}

        <div className="filelist">
          {listing?.entries.map((e) => (
            <div
              key={e.path}
              className={`filerow ${pickable(e, mode) ? "ok" : ""}`}
              onClick={() => {
                if (e.kind === "sample_project" && mode === "store") onPick(e.path, e);
                else if (e.is_dir && e.kind !== "zarr_store") go(e.path);
                else if (pickable(e, mode)) onPick(e.path, e);
              }}
              onDoubleClick={() => pickable(e, mode) && onPick(e.path, e)}
            >
              <span>{ICON[e.kind] ?? "·"}</span>
              <span style={{ flex: 1 }}>{e.name}</span>
              {pickable(e, mode) && <span className="pill">select</span>}
              {e.kind === "tiling" && <span className="muted" style={{ fontSize: 11 }}>tiles</span>}
            </div>
          ))}
          {listing && listing.entries.length === 0 && <p className="muted">no supported files or folders here</p>}
        </div>

        <div className="row" style={{ justifyContent: "space-between", marginTop: 10 }}>
          <span className="muted" style={{ fontSize: 11 }}>
            {mode === "project" && isSample
              ? "This looks like a sample folder — you can set it up directly:"
              : mode === "folder"
                ? "Double-click into a folder; use the button to pick the current one."
                : ""}
          </span>
          <div className="row" style={{ gap: 6 }}>
            {mode === "folder" && listing && (
              <button onClick={() => onPick(listing.path)}>pick this folder</button>
            )}
            {mode === "project" && isSample && listing && (
              <button onClick={() => onPick(listing.path, { kind: "dir" } as FsEntry)}>
                set up this sample
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
