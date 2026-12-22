/* The only bridge into the sandboxed page: the host stats the report needs (section 11.6). */
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("jarvis", {
  hostStats: () => ipcRenderer.invoke("host-stats"),
});
