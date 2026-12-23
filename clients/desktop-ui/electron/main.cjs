/* The desktop app (design document, section 11.6).
   It loads only its own files from app://jarvis; everything the page is allowed to reach is
   127.0.0.1:8400. No auto-update, no crash reports, spellchecker off (its dictionaries are
   Google's), and the host report leaves through the brain's WebSocket every 10 seconds. */
const { app, BrowserWindow, protocol, session, ipcMain, powerMonitor } = require("electron");
const { execFile } = require("node:child_process");
const { readFileSync, existsSync } = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

const API = "127.0.0.1:8400";
const DIST = path.join(__dirname, "..", "dist");
const MIME = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml",
  ".json": "application/json", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
  ".gif": "image/gif", ".webp": "image/webp", ".mp4": "video/mp4", ".glb": "model/gltf-binary" };

// WSLg's GPU process often fails to initialize ("Exiting GPU process due to errors").
// The face is a plain window and renders fine on the CPU, so on WSL turn hardware acceleration off.
if (process.platform === "linux" && readFileSync("/proc/version", "utf8").toLowerCase().includes("microsoft")) {
  app.disableHardwareAcceleration();
}

protocol.registerSchemesAsPrivileged([{ scheme: "app", privileges: { standard: true, secure: true, supportFetchAPI: true } }]);

app.whenReady().then(() => {
  protocol.handle("app", async (request) => {
    const url = new URL(request.url);
    let name = url.pathname;
    // The page lives on app:// and calls its own gateway with relative URLs. Forward those.
    if (name.startsWith("/v1/") || name.startsWith("/avatar") || name.startsWith("/internal/v1/avatar")) {
      const target = name.startsWith("/v1/") ? API : "127.0.0.1:8765";
      try {
        const headers = {};
        for (const [k, v] of request.headers) {
          if (!["host", "origin", "connection", "content-length"].includes(k)) headers[k] = v;
        }
        const method = request.method || "GET";
        const r = await fetch(`http://${target}${name}${url.search}`, {
          method, headers,
          body: method === "GET" || method === "HEAD" ? undefined : await request.arrayBuffer(),
        });
        return new Response(r.body, { status: r.status, headers: r.headers });
      } catch {
        return new Response(JSON.stringify({ error: { code: "E_DOWN", retry: true,
          message: "JARVIS is not answering. Is it running? (docker compose up -d)" } }),
          { status: 502, headers: { "Content-Type": "application/json" } });
      }
    }
    // Only the app's own files; nothing from the machine, nothing from the internet.
    if (name === "/" || name === "") name = "/index.html";
    const file = path.join(DIST, path.normalize(name).replace(/^(\.\.[/\\])+/, ""));
    if (!file.startsWith(DIST) || !existsSync(file)) return new Response("not found", { status: 404 });
    return new Response(readFileSync(file), { headers: { "Content-Type": MIME[path.extname(file)] ?? "application/octet-stream" } });
  });

  session.defaultSession.webRequest.onBeforeRequest((details, go) => {
    const url = details.url;
    const allowed = url.startsWith("app://") ||
      url === `http://${API}/` || url.startsWith(`http://${API}/`) || url.startsWith(`ws://${API}/`) ||
      url.startsWith("http://127.0.0.1:8765/") || url.startsWith("ws://127.0.0.1:8765/");   // the avatar stream
    if (!allowed) { go({ cancel: true }); return; }       // and the firewall watches too (section 5.4)
    go({});
  });
  session.defaultSession.setSpellCheckerEnabled(false);

  const win = new BrowserWindow({
    width: 1180, height: 820, backgroundColor: "#0b0e14",
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true, sandbox: true, nodeIntegration: false, spellcheck: false,
    },
  });
  win.loadURL("app://jarvis/index.html");
  if (process.platform === "win32") {
    app.setLoginItemSettings({ openAtLogin: true, path: process.execPath });   // start with Windows
  }

  // What the host report needs: idle time, mains power, and the GPU through nvidia-smi.
  let onAc = true;
  powerMonitor.on("on-ac", () => { onAc = true; });
  powerMonitor.on("on-battery", () => { onAc = false; });
  ipcMain.handle("host-stats", () => new Promise((resolve) => {
    const smi = existsSync("/usr/lib/wsl/lib/nvidia-smi") ? "/usr/lib/wsl/lib/nvidia-smi" : "nvidia-smi";
    execFile(smi, ["--query-gpu=temperature.memory.used", "--format=csv,noheader,nounits"],
      { timeout: 2000 }, (error, out) => {
        const [temp, used] = error ? [] : out.trim().split(/[,\s]+/).map(Number);
        resolve({
          idle_seconds: powerMonitor.getSystemIdleTime(),
          on_ac: onAc,
          gpu_temp_c: Number.isFinite(temp) ? temp : null,
          gpu_used_mb: Number.isFinite(used) ? used : null,
        });
      });
  }));
});

app.on("window-all-closed", () => app.quit());   // no hidden background life: the brain is a service
