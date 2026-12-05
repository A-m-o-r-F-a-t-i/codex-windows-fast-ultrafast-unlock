#!/usr/bin/env node
/**
 * Local forwarding proxy wire verification for Codex `service_tier` ("priority" and "ultrafast").
 * Reads active provider `base_url` from ~/.codex/config.toml, proxies `codex.exe exec`, and logs
 * exact outbound `service_tier` + upstream HTTP status & response `service_tier`.
 */

const fs = require('fs');
const path = require('path');
const http = require('http');
const https = require('https');
const { spawn } = require('child_process');

const CODEX_EXE = path.join(
  process.env.LOCALAPPDATA,
  'Programs',
  'ChatGPT-Codex-Patched',
  'resources',
  'codex.exe'
);
const CONFIG_PATH = path.join(process.env.USERPROFILE, '.codex', 'config.toml');

function readBaseUrlAndProvider() {
  const txt = fs.readFileSync(CONFIG_PATH, 'utf8');
  const provMatch = txt.match(/^\s*model_provider\s*=\s*"([^"]+)"/m);
  const provider = provMatch ? provMatch[1] : 'custom';
  const secRe = new RegExp(`\\[model_providers\\.${provider}\\]([\\s\\S]*?)(?:\\n\\[|$)`);
  const sec = txt.match(secRe);
  const urlMatch = sec ? sec[1].match(/^\s*base_url\s*=\s*"([^"]+)"/m) : null;
  if (!urlMatch) throw new Error(`Could not find base_url for provider "${provider}" in ${CONFIG_PATH}`);
  return { provider, baseUrl: urlMatch[1] };
}

async function testTier(provider, upstreamUrl, tier) {
  const upstream = new URL(upstreamUrl);
  const isHttps = upstream.protocol === 'https:';
  const client = isHttps ? https : http;
  const captured = [];

  const server = http.createServer((req, res) => {
    const chunks = [];
    req.on('data', c => chunks.push(c));
    req.on('end', () => {
      const bodyStr = Buffer.concat(chunks).toString('utf8');
      let parsed = null;
      try { parsed = JSON.parse(bodyStr); } catch {}
      const entry = {
        method: req.method,
        url: req.url,
        actorHeader: req.headers['x-openai-actor-authorization'] || null,
        hasAuth: Boolean(req.headers['authorization']),
        model: parsed?.model,
        service_tier: parsed?.service_tier,
      };
      captured.push(entry);

      const headers = { ...req.headers, host: upstream.host, connection: 'close' };
      delete headers['content-length'];
      headers['content-length'] = Buffer.byteLength(bodyStr);

      const up = client.request(
        {
          hostname: upstream.hostname,
          port: upstream.port || (isHttps ? 443 : 80),
          path: req.url,
          method: req.method,
          headers,
        },
        (upRes) => {
          entry.upstream_status = upRes.statusCode;
          res.writeHead(upRes.statusCode, upRes.headers);
          let sample = '';
          upRes.on('data', c => {
            if (sample.length < 16384) sample += c.toString('utf8');
            res.write(c);
          });
          upRes.on('end', () => {
            const m = sample.match(/"service_tier"\s*:\s*"([^"]+)"/);
            entry.upstream_service_tier = m ? m[1] : null;
            if (upRes.statusCode !== 200) entry.upstream_error = sample.slice(0, 400);
            res.end();
          });
        }
      );
      up.on('error', e => {
        entry.proxy_error = String(e);
        if (!res.headersSent) res.writeHead(502);
        res.end(String(e));
      });
      up.write(bodyStr);
      up.end();
    });
  });

  await new Promise(r => server.listen(0, '127.0.0.1', r));
  const port = server.address().port;

  const args = [
    'exec', '--ephemeral', '--skip-git-repo-check',
    '-c', 'mcp_servers={}',
    '-c', `model_providers.${provider}.base_url="http://127.0.0.1:${port}/v1"`,
    '-c', `service_tier="${tier}"`,
    `Reply with exactly: TIER_${tier.toUpperCase()}_OK`,
  ];

  const cleanEnv = { ...process.env, NO_PROXY: '127.0.0.1,localhost', no_proxy: '127.0.0.1,localhost' };
  delete cleanEnv.HTTP_PROXY; delete cleanEnv.HTTPS_PROXY;
  delete cleanEnv.http_proxy; delete cleanEnv.https_proxy;

  const res = await new Promise((resolve) => {
    const child = spawn(CODEX_EXE, args, { stdio: ['ignore', 'pipe', 'pipe'], env: cleanEnv });
    let out = '', err = '';
    const timer = setTimeout(() => {
      try { child.kill(); } catch {}
      resolve({ code: -1, out: out.trim(), err: err.trim(), timedOut: true });
    }, 30000);
    child.stdout.on('data', d => out += d.toString());
    child.stderr.on('data', d => err += d.toString());
    child.on('close', code => {
      clearTimeout(timer);
      resolve({ code, out: out.trim(), err: err.trim(), timedOut: false });
    });
  });

  server.closeAllConnections();
  server.close();
  console.log(`=== TEST service_tier="${tier}" ===`);
  console.log('CAPTURED:', JSON.stringify(captured, null, 2));
  console.log('EXIT:', res.code, '| TIMED_OUT:', res.timedOut, '| STDOUT:', res.out.slice(0, 200));
  const warns = res.err.split('\n').filter(l => /warning:/i.test(l));
  if (warns.length) console.log('WARNINGS:', warns.join(' | '));
}

(async () => {
  const { provider, baseUrl } = readBaseUrlAndProvider();
  console.log(`Provider: ${provider} | Upstream: ${baseUrl}`);
  await testTier(provider, baseUrl, 'priority');
  await testTier(provider, baseUrl, 'ultrafast');
  process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
