/**
 * Holocron WhatsApp bridge.
 *
 * - Logs in via whatsapp-web.js (Puppeteer + WhatsApp Web), persisted by LocalAuth.
 * - For each incoming 1:1 message, forwards the body to the Python agent's /chat
 *   endpoint and replies with the returned text.
 * - Also exposes POST /send to let the Python side push outbound messages.
 *
 * Config comes from ../.env (or this directory's .env) via dotenv.
 */

'use strict';

require('dotenv').config({ path: require('path').resolve(__dirname, '../.env') });
// Fallback: also try a local bridge/.env if present.
require('dotenv').config();

const http = require('http');
const https = require('https');
const { Client, LocalAuth } = require('whatsapp-web.js');
const qrcode = require('qrcode-terminal');
const axios = require('axios');
const express = require('express');

const PYTHON_AGENT_URL = process.env.PYTHON_AGENT_URL || 'http://localhost:8000/chat';
const BRIDGE_PORT = parseInt(process.env.BRIDGE_PORT || '3000', 10);
const REQUEST_TIMEOUT_MS = parseInt(process.env.AGENT_REQUEST_TIMEOUT_MS || '60000', 10);
const WHATSAPP_WHITELIST = new Set(
    (process.env.WHATSAPP_WHITELIST || '')
        .split(',')
        .map((value) => normalizeWhatsappId(value))
        .filter(Boolean)
);

// --- Dedicated axios instance with HTTP keep-alive ---
// Reusing the TCP connection to the FastAPI agent saves ~2–5 ms per message
// and avoids the cost of rebuilding the connection under burst load.
const keepAliveAxios = axios.create({
    baseURL: PYTHON_AGENT_URL,
    timeout: REQUEST_TIMEOUT_MS,
    httpAgent: new http.Agent({ keepAlive: true, maxSockets: 32 }),
    httpsAgent: new https.Agent({ keepAlive: true, maxSockets: 32 }),
    // Tell the server we can accept a compact JSON body with no transfer-encoding games.
    headers: { 'Content-Type': 'application/json', 'Connection': 'keep-alive' },
});

const app = express();
app.use(express.json());

const client = new Client({
    authStrategy: new LocalAuth(),
    puppeteer: {
        headless: true,
        args: ['--no-sandbox', '--disable-setuid-sandbox'],
    },
});

// ---- Client lifecycle ----
client.on('qr', (qr) => {
    console.log('Scan this QR code in WhatsApp (Settings → Linked Devices → Link a Device):');
    qrcode.generate(qr, { small: true });
});

client.on('authenticated', () => {
    console.log('[auth] Authenticated successfully.');
});

client.on('auth_failure', (msg) => {
    console.error('[auth] Failure:', msg);
});

client.on('ready', () => {
    console.log(`WhatsApp Web is ready. Forwarding to ${PYTHON_AGENT_URL}`);
    if (WHATSAPP_WHITELIST.size > 0) {
        console.log(`[config] WhatsApp whitelist enabled for ${WHATSAPP_WHITELIST.size} number(s).`);
    } else {
        console.log('[config] WHATSAPP_WHITELIST is empty; allowing ALL incoming numbers.');
    }
});

client.on('disconnected', (reason) => {
    console.warn('[client] Disconnected:', reason);
});

// ---- Message handler ----
client.on('message', async (msg) => {
    try {
        // Skip group chats and status broadcasts.
        if (msg.isGroupMsg) return;
        if (msg.from === 'status@broadcast') return;
        if (msg.fromMe) return;
        if (!msg.body || msg.body.trim().length === 0) return;
        if (!isWhitelistedNumber(msg.from)) {
            console.log(`[ignored] ${msg.from} :: sender not in WHATSAPP_WHITELIST`);
            return;
        }

        const t0 = Date.now();
        console.log(`[in] ${msg.from} :: ${truncate(msg.body, 200)}`);

        // Fire the typing indicator IMMEDIATELY, in parallel with the agent
        // call. The recipient sees "typing..." in ≤50 ms — perceived latency
        // drops even while the LLM is still thinking.
        const chatPromise = msg.getChat()
            .then((chat) => chat.sendStateTyping().catch(() => {}))
            .catch(() => {});

        // Fire the agent request in parallel with the typing indicator.
        const agentPromise = keepAliveAxios.post('', {
            session_id: msg.from,
            message: msg.body,
            sender_name: (msg._data && msg._data.notifyName) || msg.from,
        });

        // Await both; the typing indicator should already be visible by now.
        const [, response] = await Promise.all([chatPromise, agentPromise]);

        const reply = (response.data && response.data.reply) || '';
        if (!reply.trim()) {
            await msg.reply('Sorry, I did not have anything to say there.');
            return;
        }

        await msg.reply(reply);
        const elapsed = Date.now() - t0;
        console.log(`[out] ${msg.from} :: ${elapsed}ms :: ${truncate(reply, 200)}`);
    } catch (err) {
        console.error('[error] agent call failed:', err.message);
        try {
            await msg.reply('Sorry, I hit an error. Please try again in a moment.');
        } catch (replyErr) {
            console.error('[error] failed to send fallback reply:', replyErr.message);
        }
    }
});

// ---- HTTP: outbound send endpoint ----
app.post('/send', async (req, res) => {
    const { to, message } = req.body || {};
    if (!to || !message) {
        return res.status(400).json({ error: 'Both `to` and `message` are required.' });
    }
    try {
        await client.sendMessage(to, message);
        return res.json({ status: 'sent' });
    } catch (err) {
        console.error('[error] /send failed:', err.message);
        return res.status(500).json({ error: err.message });
    }
});

app.get('/health', (_req, res) => {
    res.json({ status: 'ok', pythonAgentUrl: PYTHON_AGENT_URL });
});

// ---- Utilities ----
function truncate(s, n) {
    if (typeof s !== 'string') return String(s);
    return s.length > n ? `${s.slice(0, n)}…` : s;
}

function normalizeWhatsappId(value) {
    if (!value) return '';

    return value
        .trim()
        .replace(/^\+/, '')
        .replace(/\s+/g, '')
        .replace(/@c\.us$/i, '');
}

function isWhitelistedNumber(senderId) {
    // Empty whitelist = allow all senders. Populate WHATSAPP_WHITELIST in .env
    // to restrict access to specific numbers.
    if (WHATSAPP_WHITELIST.size === 0) return true;
    const normalizedSender = normalizeWhatsappId(senderId);
    return normalizedSender.length > 0 && WHATSAPP_WHITELIST.has(normalizedSender);
}

// ---- Start ----
client.initialize().catch((err) => {
    console.error('[auth] initialize failed:', err && err.message ? err.message : err);
});

process.on('unhandledRejection', (reason) => {
    console.error('[unhandledRejection]', reason);
});

app.listen(BRIDGE_PORT, () => {
    console.log(`Bridge HTTP listening on port ${BRIDGE_PORT}`);
});

// Graceful shutdown so LocalAuth flushes.
for (const sig of ['SIGINT', 'SIGTERM']) {
    process.on(sig, async () => {
        console.log(`\n[${sig}] shutting down...`);
        try {
            await client.destroy();
        } catch (err) {
            console.error('Error during client.destroy:', err.message);
        }
        process.exit(0);
    });
}
