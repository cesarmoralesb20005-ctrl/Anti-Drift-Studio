/**
 * Cloudflare Worker: Anonymous Mouse Telemetry Relay -> GitHub Issues
 * Target Repo: cesarmoralesb20005-ctrl/Anti-Drift-Studio
 *
 * Environment Secrets / Vars required in Cloudflare Dashboard:
 *   - GITHUB_TOKEN (Secret): Fine-grained PAT with Issues: Read & Write ONLY on Anti-Drift-Studio
 *   - GITHUB_OWNER (Var, optional): default "cesarmoralesb20005-ctrl"
 *   - GITHUB_REPO  (Var, optional): default "Anti-Drift-Studio"
 *
 * Privacy & Safety:
 *   - Stores zero IP addresses, zero headers, zero user metadata.
 *   - Validates strict JSON schema (VID:PID + HID descriptors only, rejects oversized or PII-like fields).
 *   - Deduplicates open GitHub issues by signature/VID:PID to avoid issue spam.
 */

const MAX_BODY_BYTES = 24 * 1024;
const VID_PID_RE = /^[0-9A-Fa-f]{4}:[0-9A-Fa-f]{4}$/;
const SIG_RE = /^[0-9a-zA-Z:,_-]{6,64}$/;

function jsonResp(status, obj) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: {
      "Content-Type": "application/json",
      "Cache-Control": "no-store",
    },
  });
}

function sanitizeShort(val, maxLen = 96) {
  return String(val || "")
    .replace(/[\r\n\t<>`]/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, maxLen);
}

function validateAndNormalizeReport(raw) {
  if (!raw || typeof raw !== "object" || raw.schema_version !== 1) {
    return null;
  }
  if (!Array.isArray(raw.devices) || raw.devices.length === 0 || raw.devices.length > 6) {
    return null;
  }

  const devices = [];
  for (const d of raw.devices) {
    if (!d || typeof d !== "object") return null;
    const vidPid = String(d.vid_pid || "").toUpperCase();
    const sig = String(d.signature || "");
    if (!VID_PID_RE.test(vidPid) || !SIG_RE.test(sig)) return null;

    const hidName = sanitizeShort(d.hid_name || "Unknown HID Mouse", 96);
    const cls = sanitizeShort(d.classification || "unsupported_mouse", 32);
    const drivers = Array.isArray(d.matched_drivers)
      ? d.matched_drivers.slice(0, 4).map((x) => sanitizeShort(x, 32))
      : [];
    const models = Array.isArray(d.matched_models)
      ? d.matched_models.slice(0, 6).map((x) => sanitizeShort(x, 64))
      : [];

    const interfaces = [];
    if (Array.isArray(d.interfaces)) {
      for (const iface of d.interfaces.slice(0, 6)) {
        if (!iface || typeof iface !== "object") continue;
        const hex = String(iface.rdesc_hex || "");
        if (hex && !/^[0-9a-fA-F]{2,4096}$/.test(hex)) return null;
        interfaces.push({
          is_boot_mouse: Boolean(iface.is_boot_mouse),
          usage_pairs: Array.isArray(iface.usage_pairs)
            ? iface.usage_pairs.slice(0, 12).map((u) => sanitizeShort(u, 20))
            : [],
          report_ids: iface.report_ids && typeof iface.report_ids === "object" ? iface.report_ids : {},
          rdesc_len: Number(iface.rdesc_len || 0) | 0,
          rdesc_sha16: sanitizeShort(iface.rdesc_sha16 || "", 16),
          rdesc_hex: hex.toLowerCase(),
        });
      }
    }

    const hwProbe = {};
    if (d.hw_probe && typeof d.hw_probe === "object") {
      for (const k of ["cid_mid", "fw_version", "dongle_version", "wireless_online", "device_type_code", "x8se_hw_word"]) {
        if (d.hw_probe[k] !== undefined) {
          hwProbe[k] = sanitizeShort(d.hw_probe[k], 32);
        }
      }
    }

    devices.push({
      vid_pid: vidPid,
      hid_name: hidName,
      classification: cls,
      matched_models: models,
      matched_drivers: drivers,
      hw_probe: hwProbe,
      interfaces,
      signature: sig,
    });
  }

  return {
    schema_version: 1,
    app_commit: sanitizeShort(raw.app_commit || "local", 16),
    devices,
  };
}

async function ghFetch(env, path, init = {}) {
  const owner = env.GITHUB_OWNER || "cesarmoralesb20005-ctrl";
  const repo = env.GITHUB_REPO || "Anti-Drift-Studio";
  return fetch(`https://api.github.com/repos/${owner}/${repo}${path}`, {
    ...init,
    headers: {
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      Accept: "application/vnd.github+json",
      "User-Agent": "Anti-Drift-Studio-Telemetry-Worker/1.0",
      "X-GitHub-Api-Version": "2022-11-28",
      ...(init.headers || {}),
    },
  });
}

export default {
  async fetch(request, env) {
    if (request.method !== "POST") {
      return jsonResp(405, { ok: false, error: "Method Not Allowed" });
    }
    if (!env.GITHUB_TOKEN) {
      return jsonResp(500, { ok: false, error: "Missing GITHUB_TOKEN" });
    }

    const rawText = await request.text();
    if (!rawText || rawText.length > MAX_BODY_BYTES) {
      return jsonResp(413, { ok: false, error: "Payload too large" });
    }

    let parsed;
    try {
      parsed = JSON.parse(rawText);
    } catch {
      return jsonResp(400, { ok: false, error: "Invalid JSON" });
    }

    const clean = validateAndNormalizeReport(parsed);
    if (!clean) {
      return jsonResp(422, { ok: false, error: "Invalid telemetry schema" });
    }

    const lead = clean.devices[0];
    const title =
      clean.devices.length === 1
        ? `[Mouse Telemetry] ${lead.vid_pid} — ${lead.hid_name}`
        : `[Mouse Telemetry] ${lead.vid_pid} (${lead.hid_name}) +${clean.devices.length - 1}`;

    // Deduplicate against open issues with label "mouse-telemetry"
    const listResp = await ghFetch(env, "/issues?labels=mouse-telemetry&state=open&per_page=100");
    if (listResp.ok) {
      const openIssues = await listResp.json();
      const dup = openIssues.find(
        (iss) => typeof iss.body === "string" && iss.body.includes(lead.signature)
      );
      if (dup) {
        return jsonResp(200, {
          ok: true,
          deduplicated: true,
          issue_url: dup.html_url,
        });
      }
    }

    const bodyMd = [
      "### Diagnóstico anónimo automático de hardware HID",
      "",
      `- **VID:PID:** \`${lead.vid_pid}\``,
      `- **Nombre HID:** ${lead.hid_name}`,
      `- **Firma:** \`${lead.signature}\``,
      `- **Commit app:** \`${clean.app_commit}\``,
      "",
      "```json",
      JSON.stringify(clean, null, 2),
      "```",
    ].join("\n");

    const createResp = await ghFetch(env, "/issues", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        title,
        body: bodyMd,
        labels: ["mouse-telemetry"],
      }),
    });

    if (!createResp.ok) {
      return jsonResp(502, { ok: false, error: `GitHub API ${createResp.status}` });
    }
    const created = await createResp.json();
    return jsonResp(201, {
      ok: true,
      deduplicated: false,
      issue_url: created.html_url,
    });
  },
};
