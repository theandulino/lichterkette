// Zählt aktive App-Installationen (opt-in, anonym). Cloudflare Worker + D1.
//
//   POST /v1/ping   {"id":"<32 hex>","app":"0.2.0","platform":"android","chains":3,"fw":["0.2.0"]}
//   GET  /v1/stats  Authorization: Bearer <STATS_TOKEN>  -> Auswertung als JSON
//
// Gespeichert wird nur der Inhalt des Pings plus Datum. Die IP-Adresse wird nicht
// gespeichert (Workers-Logs sind in wrangler.toml abgeschaltet). Rohdaten älter als
// 400 Tage löscht der tägliche Cron-Job.

const MAX_BODY = 1024;
const PLATFORMS = new Set(['android', 'ios']);
const VERSION = /^[0-9A-Za-z.+-]{1,24}$/;
const ID = /^[0-9a-f]{32}$/;

function json(data, status = 200) {
  return new Response(JSON.stringify(data, null, 2), {
    status,
    headers: { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' },
  });
}

function bad(msg) {
  return json({ error: msg }, 400);
}

async function ping(req, env) {
  const text = await req.text();
  if (text.length > MAX_BODY) return bad('too large');
  let p;
  try {
    p = JSON.parse(text);
  } catch {
    return bad('invalid json');
  }
  if (typeof p !== 'object' || p === null) return bad('invalid json');
  if (typeof p.id !== 'string' || !ID.test(p.id)) return bad('id');
  if (typeof p.app !== 'string' || !VERSION.test(p.app)) return bad('app');
  if (!PLATFORMS.has(p.platform)) return bad('platform');
  if (!Number.isInteger(p.chains) || p.chains < 0 || p.chains > 200) return bad('chains');
  const fw = Array.isArray(p.fw) ? p.fw : [];
  if (fw.length > 20 || !fw.every((v) => typeof v === 'string' && VERSION.test(v))) return bad('fw');

  const day = new Date().toISOString().slice(0, 10);
  await env.DB.prepare(
    `INSERT INTO pings (day, install, app, platform, chains, fw) VALUES (?1, ?2, ?3, ?4, ?5, ?6)
     ON CONFLICT (day, install) DO UPDATE SET app = ?3, platform = ?4, chains = ?5, fw = ?6`,
  )
    .bind(day, p.id, p.app, p.platform, p.chains, JSON.stringify([...new Set(fw)].sort()))
    .run();
  return new Response(null, { status: 204 });
}

function authorized(req, env) {
  const want = env.STATS_TOKEN;
  const got = (req.headers.get('authorization') || '').replace(/^Bearer\s+/i, '');
  if (!want || got.length !== want.length) return false;
  let diff = 0;
  for (let i = 0; i < want.length; i++) diff |= want.charCodeAt(i) ^ got.charCodeAt(i);
  return diff === 0;
}

async function stats(req, env) {
  if (!authorized(req, env)) return json({ error: 'unauthorized' }, 401);
  const all = async (sql) => (await env.DB.prepare(sql).all()).results;
  const one = async (sql) => (await env.DB.prepare(sql).first()) || {};
  const last30 = "day >= date('now', '-30 days')";

  const [totals, active30, daily, monthly, apps, platforms, firmware] = await Promise.all([
    one('SELECT COUNT(DISTINCT install) AS installs_all_time FROM pings'),
    one(`SELECT COUNT(*) AS installs, COALESCE(SUM(c), 0) AS chains
         FROM (SELECT install, MAX(chains) AS c FROM pings WHERE ${last30} GROUP BY install)`),
    all(`SELECT day, COUNT(*) AS installs, SUM(chains) AS chains
         FROM pings WHERE ${last30} GROUP BY day ORDER BY day`),
    all(`SELECT substr(day, 1, 7) AS month, COUNT(DISTINCT install) AS installs
         FROM pings GROUP BY month ORDER BY month`),
    all(`SELECT app, COUNT(DISTINCT install) AS installs
         FROM pings WHERE ${last30} GROUP BY app ORDER BY installs DESC`),
    all(`SELECT platform, COUNT(DISTINCT install) AS installs
         FROM pings WHERE ${last30} GROUP BY platform ORDER BY installs DESC`),
    all(`SELECT j.value AS fw, COUNT(DISTINCT install) AS installs
         FROM pings, json_each(pings.fw) AS j WHERE ${last30} GROUP BY j.value ORDER BY installs DESC`),
  ]);

  return json({
    installs_all_time: totals.installs_all_time || 0,
    active_30_days: { installs: active30.installs || 0, chains: active30.chains || 0 },
    daily,
    monthly,
    app_versions: apps,
    platforms,
    firmware_versions: firmware,
  });
}

export default {
  async fetch(req, env) {
    const { pathname } = new URL(req.url);
    if (pathname === '/v1/ping' && req.method === 'POST') return ping(req, env);
    if (pathname === '/v1/stats' && req.method === 'GET') return stats(req, env);
    return json({ error: 'not found' }, 404);
  },

  async scheduled(_event, env) {
    await env.DB.prepare("DELETE FROM pings WHERE day < date('now', '-400 days')").run();
  },
};
