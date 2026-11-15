export {};

declare global {
  interface Window {
    mechscapeDesktop?: {
      openPath(kind: "project" | "snapshot" | "folder" | "microscopy" | "plugin" | "recipe", defaultPath?: string): Promise<string | null>;
      saveSnapshot(suggestedName: string): Promise<string | null>;
      chooseEditableCopy(): Promise<string | null>;
      onOpenSnapshot(callback: (filePath: string) => void): () => void;
      onSidecarCrash(callback: (detail: { code: number | null; signal: string | null }) => void): () => void;
    };
  }
}
