import crypto from "node:crypto";
import dns from "node:dns/promises";
import net from "node:net";
import express from "express";
import puppeteer from "puppeteer";

const app = express();
app.set("trust proxy", 1);
app.use(express.json({ limit: "32kb" }));

const PORT = Number(process.env.PORT || 10000);
const SHARED_SECRET = process.env.CAPTCHA_PORTAL_SECRET || "";
const PUBLIC_BASE_URL = (process.env.PUBLIC_BASE_URL || "").replace(/\/$/, "");
const SESSION_TTL_MS = 10 * 60 * 1000;
const sessions = new Map();
const ALLOWED_HOSTS = [/^(?:www\\.)?animeflv\\.[a-z]{2,}$/i, /^(?:www\\.)?jkanime\\.[a-z]{2,}$/i];


function isPublicAddress(address) {
  if (net.isIP(address) === 4) {
    const p = address.split(".").map(Number);
    return !(p[0] === 0 || p[0] === 10 || p[0] === 127 ||
      (p[0] === 169 && p[1] === 254) || (p[0] === 172 && p[1] >= 16 && p[1] <= 31) ||
      (p[0] === 192 && p[1] === 168) || (p[0] === 100 && p[1] >= 64 && p[1] <= 127) ||
      p[0] >= 224);
  }
  if (net.isIP(address) === 6) {
    const a = address.toLowerCase();
    return !(a === "::" || a === "::1" || a.startsWith("fc") || a.startsWith("fd") ||
      a.startsWith("fe8") || a.startsWith("fe9") || a.startsWith("fea") || a.startsWith("feb") ||
      a.startsWith("::ffff:"));
  }
  return false;
}
async function publicHost(hostname) {
  try {
    const records = await dns.lookup(hostname, { all: true, verbatim: true });
    return records.length > 0 && records.every((record) => isPublicAddress(record.address));
  } catch { return false; }
}

function allowedUrl(value) {
  let url;
  try { url = new URL(value); } catch { return false; }
  return url.protocol === "https:" && ALLOWED_HOSTS.some((rule) => rule.test(url.hostname));
}
function safeEqual(a, b) {
  const aa = Buffer.from(String(a || ""));
  const bb = Buffer.from(String(b || ""));
  return aa.length === bb.length && crypto.timingSafeEqual(aa, bb);
}
function serviceAuth(req, res, next) {
  if (!SHARED_SECRET || !safeEqual(req.get("x-portal-secret"), SHARED_SECRET)) {
    return res.status(401).json({ error: "unauthorized" });
  }
  next();
}
function sessionAuth(req, res, next) {
  const session = sessions.get(req.params.id);
  if (!session || session.expiresAt < Date.now()) {
    if (session) closeSession(req.params.id);
    return res.status(404).send("La sesión ha caducado.");
  }
  if (!safeEqual(req.query.token || req.get("x-session-token"), session.token)) {
    return res.status(403).send("Enlace de sesión no válido.");
  }
  req.session = session;
  next();
}
async function closeSession(id) {
  const s = sessions.get(id);
  if (!s) return;
  sessions.delete(id);
  try { await s.browser.close(); } catch {}
}
setInterval(() => {
  for (const [id, s] of sessions) if (s.expiresAt < Date.now()) void closeSession(id);
}, 30_000).unref();

app.get("/health", (_req, res) => res.json({ status: "ok" }));

app.post("/api/sessions", serviceAuth, async (req, res) => {
  const { url } = req.body || {};
  if (!allowedUrl(url)) return res.status(400).json({ error: "Solo se admiten páginas HTTPS de AnimeFLV o JKAnime." });
  if (sessions.size >= 8) return res.status(429).json({ error: "Portal ocupado; inténtalo más tarde." });
  let browser;
  try {
    browser = await puppeteer.launch({
      headless: true,
      args: ["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"]
    });
    const page = await browser.newPage();
    await page.setRequestInterception(true);
    page.on("request", async (request) => {
      try {
        const target = new URL(request.url());
        if (["data:", "blob:", "about:"].includes(target.protocol)) return request.continue();
        if (!["http:", "https:"].includes(target.protocol) || !target.hostname ||
            !(await publicHost(target.hostname))) return request.abort("blockedbyclient");
        return request.continue();
      } catch { return request.abort("blockedbyclient"); }
    });
    await page.setViewport({ width: 1280, height: 900 });
    const found = new Set();
    page.on("response", async (response) => {
      try {
        const headers = response.headers();
        const type = (headers["content-type"] || "").toLowerCase();
        const responseUrl = response.url();
        if (type.startsWith("video/") || /\.m3u8(?:$|\?)/i.test(responseUrl) || /\.mp4(?:$|\?)/i.test(responseUrl)) {
          found.add(responseUrl);
        }
      } catch {}
    });
    const id = crypto.randomBytes(18).toString("hex");
    const token = crypto.randomBytes(32).toString("hex");
    const session = { browser, page, token, found, expiresAt: Date.now() + SESSION_TTL_MS, createdAt: Date.now() };
    sessions.set(id, session);
    await page.goto(url, { waitUntil: "domcontentloaded", timeout: 45_000 });
    const base = PUBLIC_BASE_URL || `${req.protocol}://${req.get("host")}`;
    res.json({ id, token, url: `${base}/s/${id}?token=${token}`, expiresInSeconds: SESSION_TTL_MS / 1000 });
  } catch (error) {
    if (browser) try { await browser.close(); } catch {}
    res.status(502).json({ error: "No se pudo abrir la página en el navegador remoto.", detail: String(error.message || error).slice(0, 300) });
  }
});

app.get("/s/:id", sessionAuth, (_req, res) => {
  res.type("html").send(`<!doctype html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Verificación manual</title><style>body{font:16px system-ui;max-width:980px;margin:24px auto;padding:0 16px;background:#111;color:#eee}img{width:100%;border:1px solid #555}button,input{font:inherit;padding:10px;margin:4px}input{width:55%}small{color:#aaa}</style><h2>Verificación manual</h2><p>Completa tú mismo el CAPTCHA o la comprobación que aparezca. No se intenta resolver automáticamente. La sesión caduca en 10 minutos.</p><img id="shot" alt="Vista del navegador remoto"><p><input id="x" type="number" placeholder="X"><input id="y" type="number" placeholder="Y"><button onclick="clickAt()">Pulsar</button></p><p><input id="txt" placeholder="Texto para escribir"><button onclick="typeText()">Escribir</button><button onclick="refresh()">Actualizar</button></p><p id="status"><small>Esperando…</small></p><script>
const id=${JSON.stringify(_req.params.id)}, token=new URLSearchParams(location.search).get("token");
async function api(path,body){const r=await fetch(path+"?token="+encodeURIComponent(token),{method:body?"POST":"GET",headers:body?{"Content-Type":"application/json"}:{},body:body?JSON.stringify(body):undefined});if(!r.ok)throw Error(await r.text());return r;}
async function refresh(){try{const r=await api("/session/"+id+"/screenshot");document.getElementById("shot").src=URL.createObjectURL(await r.blob());const s=await (await api("/session/"+id+"/status")).json();document.getElementById("status").textContent=s.found?"Se detectó una posible URL multimedia. Puedes volver al bot.":"Navega y completa la verificación manualmente."; }catch(e){document.getElementById("status").textContent=e.message;}}
async function clickAt(){try{const px=Number(document.getElementById("x").value),py=Number(document.getElementById("y").value);await api("/session/"+id+"/click",{x:px,y:py});await refresh();}catch(e){document.getElementById("status").textContent=e.message;}}
async function typeText(){try{const value=document.getElementById("txt").value;await api("/session/"+id+"/type",{text:value});await refresh();}catch(e){document.getElementById("status").textContent=e.message;}}
setInterval(refresh,3000);refresh();
</script></html>`);
});

app.get("/session/:id/screenshot", sessionAuth, async (req, res) => {
  try { res.type("jpeg").send(await req.session.page.screenshot({ type: "jpeg", quality: 65 })); }
  catch { res.status(502).send("No se pudo capturar la pantalla."); }
});
app.get("/session/:id/status", sessionAuth, (req, res) => res.json({ found: req.session.found.size > 0 }));
app.post("/session/:id/click", sessionAuth, async (req, res) => {
  const { x, y } = req.body || {};
  if (!Number.isFinite(x) || !Number.isFinite(y) || x < 0 || y < 0 || x > 1280 || y > 900) return res.status(400).send("Coordenadas no válidas.");
  try { await req.session.page.mouse.click(x, y); res.json({ ok: true }); }
  catch { res.status(502).send("No se pudo pulsar."); }
});
app.post("/session/:id/type", sessionAuth, async (req, res) => {
  const text = String(req.body?.text || "");
  if (text.length > 200 || /[\u0000-\u0008\u000b\u000c\u000e-\u001f]/.test(text)) return res.status(400).send("Texto no válido.");
  try { await req.session.page.keyboard.type(text); res.json({ ok: true }); }
  catch { res.status(502).send("No se pudo escribir."); }
});
app.post("/api/sessions/:id/result", serviceAuth, (req, res) => {
  const s = sessions.get(req.params.id);
  if (!s || s.expiresAt < Date.now()) return res.status(404).json({ error: "expired" });
  res.json({ mediaUrls: [...s.found].slice(0, 5) });
});
app.delete("/api/sessions/:id", serviceAuth, async (req, res) => {
  await closeSession(req.params.id);
  res.json({ ok: true });
});

app.listen(PORT, "0.0.0.0", () => console.log(`Manual verification portal listening on ${PORT}`));
