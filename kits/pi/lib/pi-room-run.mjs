// pi-room-run.mjs <pi cli.js> [pi arguments]
//
// Runs pi in JSON mode and prints what it is doing as it does it: the room's console records only what reaches
// the terminal, and pi's print mode writes nothing until it has finished. Exit status is pi's own, or 1 when the
// last reply ended in an error, an abort or the output token limit (which print mode reported, and JSON mode does not).
import { spawn } from 'node:child_process';
import { constants } from 'node:os';
import { StringDecoder } from 'node:string_decoder';

const DIM = '\x1b[2m', BOLD = '\x1b[1m', OFF = '\x1b[0m';
const PLAIN = OFF;              // looks like plain text, and stays out of the transcript
const FLUSH_MS = 100;            // deltas arrive token by token: gather them so the recording is not one event each
const FLUSH_CHARS = 4096;
const HEAD = 8, TAIL = 8, WIDTH = 300;  // of a tool's output, and of one of its lines
const PROGRESS = 500;            // characters of a tool call being written per sign of life
const DRAIN_MS = 2000;           // after pi exits, how long to wait for its pipes to close

// The room also reads the terminal line by line into the run's transcript, and takes a JSON object on a line for
// the agent's own event (status, token usage). A line holding an escape is left to the recording, so everything but
// pi's own words ends with one: a prompt, a file or a command's output can never be read as an event.
let pending = '', timer = null, lineStart = true, inked = '', brace = false;
function flush() {
  clearTimeout(timer);
  timer = null;
  if (pending) process.stdout.write(pending);
  pending = '';
}
function put(text, style = '') {
  if (!text) return;
  text.split('\n').forEach((part, i) => {
    if (i) {                     // end the line before this part
      if (inked || brace) pending += OFF;
      pending += '\n';
      inked = '';
      brace = false;
    }
    if (!part) return;
    if (style !== inked) pending += (inked ? OFF : '') + style;  // an escape only where the style changes
    inked = style;
    brace ||= part.includes('{');
    pending += part;
  });
  lineStart = text.endsWith('\n');
  if (pending.length >= FLUSH_CHARS) flush();
  else timer ||= setTimeout(flush, FLUSH_MS);
}
const newline = () => { if (!lineStart) put('\n'); };
const line = (text, style = '') => { newline(); put(text, style); put('\n'); };

// Model and tool text is shown, never obeyed: escape sequences and control characters stay out of the terminal.
const clean = (text) => String(text ?? '')
  .replace(/\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b\n]*(?:\x07|\x1b\\)|.)?/g, '')
  .replace(/[\x00-\x08\x0b-\x1f\x7f-\x9f]/g, '');
const clip = (text, width = WIDTH) => (text.length > width ? `${text.slice(0, width)}…` : text);

function excerpt(text) {
  const all = clean(text).replace(/\n+$/, '').split('\n');
  const kept = all.length > HEAD + TAIL
    ? [...all.slice(0, HEAD), `… ${all.length - HEAD - TAIL} lines not shown …`, ...all.slice(-TAIL)] : all;
  return kept.map((x) => `  ${clip(x)}`).join('\n');
}

let block = null;                // the streamed block on screen: "<contentIndex>:<kind>"
let streamed = new Set();        // content blocks of the current reply already printed from their deltas
let composing = null;            // the tool call being written: {name, chars, marks}
let badEnd = false;

function stream(index, kind, text) {
  const key = `${index}:${kind}`;
  if (block !== key) {
    newline();
    put('\n');
    line(kind === 'thinking' ? '[thinking]' : '[pi]', kind === 'thinking' ? DIM : BOLD);
    block = key;
  }
  streamed.add(index);
  put(clean(text), kind === 'thinking' ? DIM : '');
}

function call(name, args = {}) {
  const path = clean(args.path ?? args.file_path ?? '');
  if (name === 'bash' && args.command != null) return excerpt(args.command).trimStart();
  if (name === 'write' && path) return `${path} (${String(args.content ?? '').replace(/\n$/, '').split('\n').length} lines)`;
  if (name === 'edit' && path) return Array.isArray(args.edits) ? `${path} (${args.edits.length} edits)` : path;
  if (name === 'read' && path) return args.offset ? `${path} from line ${Number(args.offset)}` : path;
  if (name === 'ls') return path || '.';
  if (name === 'grep' || name === 'find') return `${clean(args.pattern ?? '')}${path ? ` in ${path}` : ''}`.trim() || '.';
  return clip(clean(JSON.stringify(args)));
}

const resultText = (result) => (Array.isArray(result?.content) ? result.content : [])
  .map((c) => (c?.type === 'text' ? c.text : c?.type ? `[${c.type}]` : '')).join('\n');

function finished(message = {}) {
  badEnd = false;
  if (message.role === 'user') {
    const c = message.content;
    line('[prompt]', BOLD);
    line(clean(typeof c === 'string' ? c : resultText({ content: c })), PLAIN);
  } else if (message.role === 'assistant') {
    (Array.isArray(message.content) ? message.content : []).forEach((c, i) => {
      if (streamed.has(i)) return;
      if (c?.type === 'text' && c.text) stream(i, 'text', c.text);
      if (c?.type === 'thinking' && c.thinking) stream(i, 'thinking', c.thinking);
    });
    const why = {
      error: message.errorMessage || 'Request error',
      aborted: message.errorMessage || 'Request aborted',
      length: 'Response was truncated: the model reached its output token limit.',
    }[message.stopReason];
    if (why) { badEnd = true; line(`✗ ${clean(why)}`); }
  }
  block = null;
  streamed = new Set();
  composing = null;
}

function show(e) {
  switch (e.type) {
    case 'session':
      line(`pi in ${clean(e.cwd)}`, DIM);
      break;
    case 'message_update': {
      const d = e.assistantMessageEvent || {};
      if (d.type === 'text_delta') stream(d.contentIndex, 'text', d.delta);
      else if (d.type === 'thinking_delta') stream(d.contentIndex, 'thinking', d.delta);
      else if (d.type === 'toolcall_start') composing = { name: clean(d.toolName), chars: 0, marks: 0 };
      else if (d.type === 'toolcall_delta' && composing) {
        composing.chars += String(d.delta ?? '').length;
        while (composing.chars >= (composing.marks + 1) * PROGRESS) {
          if (!composing.marks) { newline(); put(`… composing ${composing.name} `, DIM); block = null; }
          put('.', DIM);
          composing.marks += 1;
        }
      }
      break;
    }
    case 'message_end':
      finished(e.message);
      break;
    case 'entry_appended':       // pi took its last reply back out (to retry or compact): print mode no longer saw it
      if (e.entry?.type === 'context_edit') badEnd = false;
      break;
    case 'tool_execution_start':
      newline();
      put('\n');
      line(`▶ ${clean(e.toolName)}  ${call(e.toolName, e.args)}`, BOLD);
      block = null;
      break;
    case 'tool_execution_end': {
      const out = resultText(e.result);
      if (out.trim()) line(excerpt(out), DIM);
      const took = typeof e.durationMs === 'number' ? ` ${(e.durationMs / 1000).toFixed(1)}s` : '';
      line(e.isError ? `✗ failed${took}` : `✓${took}`, e.isError ? BOLD : DIM);
      break;
    }
    case 'auto_retry_start':
      line(`↻ retry ${e.attempt} of ${e.maxAttempts} in ${e.delayMs / 1000}s: ${clip(clean(e.errorMessage))}`, DIM);
      break;
    case 'auto_retry_end':
      if (!e.success) line(`✗ retries failed: ${clip(clean(e.finalError))}`);
      break;
    case 'compaction_start':
      line(`… compacting the context (${clean(e.reason)})`, DIM);
      break;
    case 'compaction_end':
      if (e.errorMessage) line(`✗ compaction failed: ${clip(clean(e.errorMessage))}`);
      else line(e.aborted ? '… compaction aborted' : '… context compacted', DIM);
      break;
    default:                     // lifecycle events with nothing of their own to show
  }
}

function record(raw) {
  const text = raw.replace(/\r$/, '');
  if (!text) return;
  let event = null;
  try { event = JSON.parse(text); } catch { /* not an event: shown as it is, below */ }
  if (!event || typeof event !== 'object') { line(clean(text)); return; }
  try { show(event); } catch (err) { line(`[pi-room: could not show a ${clean(event.type)} event: ${clean(err.message)}]`); }
}

const [cli, ...args] = process.argv.slice(2);
if (!cli) {
  process.stderr.write('usage: pi-room-run.mjs <pi cli.js> [pi arguments]\n');
  process.exit(2);
}
process.stdout.on('error', (err) => { if (err.code !== 'EPIPE') throw err; });
const child = spawn(process.execPath, [cli, ...args], { stdio: ['ignore', 'pipe', 'pipe'] });
for (const name of ['SIGINT', 'SIGTERM', 'SIGHUP']) process.on(name, () => child.kill(name));

// Whole lines only, so that stderr never lands inside a line of a reply. Split on LF only: U+2028 and U+2029 are
// legal inside a JSON string, so readline would break the records.
function lines(source, each) {
  const decoder = new StringDecoder('utf8');
  let rest = '';
  source.on('data', (chunk) => {
    const parts = (rest + decoder.write(chunk)).split('\n');
    rest = parts.pop();
    parts.forEach(each);
  });
  return () => { const last = rest + decoder.end(); rest = ''; if (last) each(last); };
}
const endOut = lines(child.stdout, record);
const endErr = lines(child.stderr, (text) => line(clean(text)));

let done = false;
function finish(code, signal) {
  if (done) return;
  done = true;
  endOut();
  endErr();
  newline();
  flush();
  child.stdout.destroy();
  child.stderr.destroy();
  process.exitCode = signal ? 128 + (constants.signals[signal] || 0) : code || (badEnd ? 1 : 0);
}
child.on('error', (err) => {
  line(`pi-room: could not start pi: ${clean(err.message)}`);
  finish(1, null);
});
child.on('close', finish);
// A process pi left behind can hold its pipes open long after pi has gone: read what is there, then stop waiting.
child.on('exit', (code, signal) => setTimeout(() => finish(code, signal), DRAIN_MS).unref());
