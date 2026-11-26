// Dev-only: print the visible text of the KPI Intelligence window via WebView2's local debug port (9333).
const targets = await (await fetch("http://127.0.0.1:9333/json")).json();
const page = targets.find((t) => t.type === "page" && (t.title === "KPI Intelligence" || /tauri\.localhost|localhost:1420/.test(t.url)));
if (!page) { console.log("NO_KPI_PAGE"); process.exit(0); }
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((r) => (ws.onopen = r));
ws.onmessage = (e) => {
  const m = JSON.parse(e.data);
  if (m.id === 1) { console.log(m.result?.result?.value ?? ""); process.exit(0); }
};
ws.send(JSON.stringify({ id: 1, method: "Runtime.evaluate", params: { expression: "document.body.innerText", returnByValue: true } }));
setTimeout(() => process.exit(0), 8000);
