import http from "node:http";
import { init } from "@heyputer/puter.js/src/init.cjs";

const PORT = Number(process.env.PORT || 3001);
const DEFAULT_MODEL = (process.env.PUTER_IMAGE_MODEL || "gpt-image-1-mini").trim();

function getAuthToken() {
  return (process.env.PUTER_AUTH_TOKEN || process.env.PUTER_API_KEY || "").trim();
}

let cachedToken = "";
let cachedPuter = null;

function getPuterClient() {
  const token = getAuthToken();
  if (!token) {
    throw new Error(
      "PUTER_AUTH_TOKEN (or PUTER_API_KEY) is not set. Add your Puter token to .env."
    );
  }
  if (!cachedPuter || cachedToken !== token) {
    cachedPuter = init(token);
    cachedToken = token;
  }
  return cachedPuter;
}

function sendJson(res, statusCode, payload) {
  const body = JSON.stringify(payload);
  res.writeHead(statusCode, {
    "Content-Type": "application/json; charset=utf-8",
    "Content-Length": Buffer.byteLength(body),
  });
  res.end(body);
}

async function readJsonBody(req) {
  const chunks = [];
  let total = 0;
  for await (const chunk of req) {
    total += chunk.length;
    if (total > 1024 * 1024) {
      throw new Error("Request body too large");
    }
    chunks.push(chunk);
  }
  const raw = Buffer.concat(chunks).toString("utf-8");
  return raw ? JSON.parse(raw) : {};
}

async function resolveImageToBuffer(result) {
  if (!result) {
    throw new Error("Puter txt2img returned an empty result");
  }

  // Direct Buffer / Uint8Array
  if (Buffer.isBuffer(result)) {
    return { buffer: result, mimeType: "image/png" };
  }
  if (result instanceof Uint8Array) {
    return { buffer: Buffer.from(result), mimeType: "image/png" };
  }

  // Blob-like response
  if (typeof result.arrayBuffer === "function") {
    const ab = await result.arrayBuffer();
    return {
      buffer: Buffer.from(ab),
      mimeType: result.type || "image/png",
    };
  }

  // Node.js Puter txt2img response: string or object with .src / toString()
  const src =
    typeof result === "string"
      ? result
      : typeof result.src === "string"
        ? result.src
        : typeof result.url === "string"
          ? result.url
          : String(result);

  if (src.startsWith("data:")) {
    const match = /^data:([^;]+);base64,(.+)$/s.exec(src);
    if (!match) {
      throw new Error("Invalid data URI returned by Puter txt2img");
    }
    return {
      mimeType: match[1] || "image/png",
      buffer: Buffer.from(match[2], "base64"),
    };
  }

  if (src.startsWith("http://") || src.startsWith("https://")) {
    const resp = await fetch(src);
    if (!resp.ok) {
      throw new Error(`Failed to download generated image from Puter URL (HTTP ${resp.status})`);
    }
    const contentType = (resp.headers.get("content-type") || "image/png").split(";")[0].trim();
    const ab = await resp.arrayBuffer();
    return {
      mimeType: contentType || "image/png",
      buffer: Buffer.from(ab),
    };
  }

  throw new Error(`Unsupported Puter txt2img output format: ${src.slice(0, 120)}`);
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url || "/", `http://${req.headers.host || "localhost"}`);

  if (req.method === "GET" && url.pathname === "/health") {
    const configured = Boolean(getAuthToken());
    return sendJson(res, 200, {
      ok: true,
      configured,
      default_model: DEFAULT_MODEL,
      node_version: process.version,
    });
  }

  if (req.method === "POST" && url.pathname === "/txt2img") {
    try {
      const body = await readJsonBody(req);
      const prompt = typeof body.prompt === "string" ? body.prompt.trim() : "";
      if (!prompt) {
        return sendJson(res, 400, { error: "prompt is required" });
      }

      const puter = getPuterClient();
      const model =
        typeof body.model === "string" && body.model.trim() ? body.model.trim() : DEFAULT_MODEL;

      const options = {};
      if (model) options.model = model;
      if (typeof body.quality === "string" && body.quality.trim()) {
        options.quality = body.quality.trim();
      }
      if (typeof body.aspect_ratio === "string" && body.aspect_ratio.trim()) {
        options.aspect_ratio = body.aspect_ratio.trim();
      }

      const rawImage = await puter.ai.txt2img(prompt, options);
      const { buffer, mimeType } = await resolveImageToBuffer(rawImage);

      return sendJson(res, 200, {
        mime_type: mimeType,
        size_bytes: buffer.length,
        model,
        data_base64: buffer.toString("base64"),
      });
    } catch (err) {
      const message =
        err?.message ??
        err?.error?.message ??
        (typeof err === "string" ? err : "Unknown Puter error");
      const status = message.includes("PUTER_AUTH_TOKEN") ? 503 : 500;
      console.error("[puter] txt2img error:", message);
      return sendJson(res, status, { error: message });
    }
  }

  return sendJson(res, 404, { error: "Not found" });
});

server.listen(PORT, "0.0.0.0", () => {
  console.log(
    `[puter] Listening on :${PORT} (node ${process.version}, configured=${Boolean(getAuthToken())}, default_model=${DEFAULT_MODEL})`
  );
});
