// Development server: serves index.html with hot reload (plugins from bunfig.toml) and
// proxies /api + /ws to a running control plane, so the UI talks to real data on one
// origin. Point it with VOWIFI_DEV_API (default https://localhost:8443); its self-signed
// certificate is accepted. The session cookie is `Secure`, which browsers allow on
// http://localhost.
import type { ServerWebSocket } from "bun";
import index from "./index.html";

const API = (process.env.VOWIFI_DEV_API || "https://localhost:8443").replace(
  /\/+$/,
  "",
);
const WS_API = API.replace(/^http/, "ws");
const PORT = Number(process.env.PORT || 5173);
const tls = { rejectUnauthorized: false };

async function proxy(req: Request): Promise<Response> {
  const url = new URL(req.url);
  const headers = new Headers(req.headers);
  headers.delete("host");
  // Keep bodies byte-for-byte: Bun's fetch would decompress but leave Content-Encoding.
  headers.set("accept-encoding", "identity");
  try {
    return await fetch(API + url.pathname + url.search, {
      method: req.method,
      headers,
      body: req.body,
      redirect: "manual",
      tls,
    });
  } catch (e) {
    return Response.json(
      { detail: `dev proxy: ${API} unreachable (${e})` },
      { status: 502 },
    );
  }
}

// /ws relay: browser <-> this server <-> control plane, with the browser's cookie passed on
// (the manager checks the login on the upgrade). Messages sent before the upstream socket
// opens are queued.
type Relay = {
  path: string;
  cookie: string;
  upstream?: WebSocket;
  queue: (string | Buffer)[];
};

Bun.serve<Relay>({
  port: PORT,
  development: { hmr: true, console: true },
  routes: {
    "/api/*": proxy,
    "/ws": (req, server) => {
      const url = new URL(req.url);
      const data = {
        path: url.pathname + url.search,
        cookie: req.headers.get("cookie") ?? "",
        queue: [],
      };
      return server.upgrade(req, { data })
        ? undefined
        : new Response("upgrade failed", { status: 400 });
    },
    "/*": index,
  },
  websocket: {
    open(ws: ServerWebSocket<Relay>) {
      const up = new WebSocket(WS_API + ws.data.path, {
        headers: { cookie: ws.data.cookie },
        tls,
      });
      ws.data.upstream = up;
      up.onopen = () => {
        for (const m of ws.data.queue) up.send(m);
        ws.data.queue = [];
      };
      up.onmessage = (e) => ws.send(e.data);
      up.onclose = (e) => ws.close(e.code === 1005 ? 1000 : e.code, e.reason);
      up.onerror = () => ws.close(1011, "dev proxy: upstream error");
    },
    message(ws, msg) {
      const up = ws.data.upstream;
      if (up?.readyState === WebSocket.OPEN) up.send(msg);
      else ws.data.queue.push(msg);
    },
    close(ws) {
      ws.data.upstream?.close();
    },
  },
});

console.log(`WebUI dev server on http://localhost:${PORT} (API: ${API})`);
