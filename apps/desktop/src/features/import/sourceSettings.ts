import type { ImportSettings } from "../../api/client";

export function withRawSource(settings: ImportSettings, source_folder: string): ImportSettings {
  if (source_folder === settings.source_folder) return settings;
  return {...settings, source_folder, sample_folder: "", selected_modality_ids: [], processing_mode: "workflow", processed_dir: "", sample_id: "", sample_manifest: "", acquisition_id: "",
    tiling_folder: "", base_dir: "", qi_folder: "", import_qi: true,
    selected_collection_ids: [], collection_overrides: {}, preprocessing_recipe: null, preview_recipe_hash: ""};
}
