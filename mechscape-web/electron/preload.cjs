const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("mechscapeDesktop", {
  openPath: (kind) => ipcRenderer.invoke("dialog:open", kind),
  saveSnapshot: (suggestedName) => ipcRenderer.invoke("dialog:save-snapshot", suggestedName),
  chooseEditableCopy: () => ipcRenderer.invoke("dialog:editable-copy"),
  onOpenSnapshot: (callback) => {
    const listener = (_event, filePath) => callback(filePath);
    ipcRenderer.on("snapshot:open", listener);
    return () => ipcRenderer.removeListener("snapshot:open", listener);
  },
  onSidecarCrash: (callback) => {
    const listener = (_event, detail) => callback(detail);
    ipcRenderer.on("sidecar:crashed", listener);
    return () => ipcRenderer.removeListener("sidecar:crashed", listener);
  },
});
