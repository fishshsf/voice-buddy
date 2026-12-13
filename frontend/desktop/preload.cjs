const { contextBridge, ipcRenderer } = require('electron')
contextBridge.exposeInMainWorld('buddy', {
  call: (name, data) => ipcRenderer.invoke('buddy', name, data),
})
