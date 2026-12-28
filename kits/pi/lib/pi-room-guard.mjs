import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const THINKING_RANKS = ['off', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max'];
const ANNOTATED_TOOLS = new Set(['bash', 'write', 'edit']);

function readTrimmed(filePath) {
  try {
    return fs.readFileSync(filePath, 'utf8').trim();
  } catch {
    return null;
  }
}

function positiveFinite(raw) {
  if (raw === undefined || raw === null || String(raw).trim() === '') return null;
  const n = Number(raw);
  return Number.isFinite(n) && n > 0 ? n : null;
}

function detectCgroupTags() {
  const cgroupRoot = process.env.PI_ROOM_CGROUP_ROOT || '/sys/fs/cgroup';
  const hostCpus = positiveFinite(process.env.PI_ROOM_HOST_CPUS) ?? Math.max(1, os.cpus()?.length || 1);
  const hostMemBytes = positiveFinite(process.env.PI_ROOM_HOST_MEM_BYTES) ?? os.totalmem();

  let cpuLimit = null;
  const cpuMax = readTrimmed(path.join(cgroupRoot, 'cpu.max'));
  if (cpuMax !== null) {
    const [quota, period] = cpuMax.split(/\s+/);
    if (quota && quota !== 'max') {
      const q = Number(quota);
      const p = Number(period);
      if (Number.isFinite(q) && Number.isFinite(p) && q > 0 && p > 0) {
        cpuLimit = q / p;
      }
    }
  } else {
    const qRaw = readTrimmed(path.join(cgroupRoot, 'cpu', 'cpu.cfs_quota_us'));
    const pRaw = readTrimmed(path.join(cgroupRoot, 'cpu', 'cpu.cfs_period_us'));
    if (qRaw !== null && pRaw !== null) {
      const q = Number(qRaw);
      const p = Number(pRaw);
      if (Number.isFinite(q) && Number.isFinite(p) && q > 0 && p > 0) {
        cpuLimit = q / p;
      }
    }
  }

  let cpuTag = null;
  if (cpuLimit !== null && cpuLimit < hostCpus - 1e-6) {
    const limitStr = Number.isInteger(Math.round(cpuLimit * 10) / 10) && Math.abs(cpuLimit - Math.round(cpuLimit)) < 1e-6
      ? String(Math.round(cpuLimit))
      : cpuLimit.toFixed(1);
    cpuTag = `${limitStr}/${hostCpus}`;
  }

  let memBytes = null;
  const memMax = readTrimmed(path.join(cgroupRoot, 'memory.max'));
  if (memMax !== null) {
    if (memMax !== 'max') {
      const b = Number(memMax);
      if (Number.isFinite(b) && b > 0) memBytes = b;
    }
  } else {
    const memV1 = readTrimmed(path.join(cgroupRoot, 'memory', 'memory.limit_in_bytes'));
    if (memV1 !== null) {
      const b = Number(memV1);
      if (Number.isFinite(b) && b > 0) memBytes = b;
    }
  }

  let memTag = null;
  if (memBytes !== null && memBytes < hostMemBytes * 0.99) {
    memTag = memBytes >= 1024 ** 3
      ? `${(memBytes / (1024 ** 3)).toFixed(1)}GiB`
      : `${Math.round(memBytes / (1024 ** 2))}MiB`;
  }

  return { cpuTag, memTag };
}

function formatElapsed(elapsedSec) {
  if (elapsedSec >= 60) {
    return `${Math.floor(elapsedSec / 60)}m${String(elapsedSec % 60).padStart(2, '0')}s`;
  }
  return `${elapsedSec}s`;
}

export default function (pi) {
  const sessionStartMs = Date.now();

  const raw = process.env.PI_ROOM_BASH_TIMEOUT;
  const fallback = raw === undefined || raw === '' ? 300 : Number(raw);
  if (Number.isFinite(fallback) && fallback > 0) {
    pi.on('tool_call', (event) => {
      if (event?.toolName === 'bash' && event.input && typeof event.input === 'object' && event.input.timeout == null) {
        event.input.timeout = fallback;
      }
    });
  }

  if (process.env.PI_ROOM_TELEMETRY !== '0') {
    const { cpuTag, memTag } = detectCgroupTags();
    const callStarts = new Map();

    pi.on('tool_execution_start', (event) => {
      if (event?.toolCallId) callStarts.set(event.toolCallId, Date.now());
    });

    pi.on('tool_execution_end', (event) => {
      if (event?.toolCallId) callStarts.delete(event.toolCallId);
    });

    pi.on('tool_result', (event) => {
      if (!ANNOTATED_TOOLS.has(event?.toolName)) return undefined;
      if (!Array.isArray(event.content)) return undefined;

      let toolSec;
      if (typeof event.structuredContent?.wall_time_seconds === 'number' && Number.isFinite(event.structuredContent.wall_time_seconds)) {
        toolSec = Math.max(0, event.structuredContent.wall_time_seconds);
      } else if (event.toolCallId && callStarts.has(event.toolCallId)) {
        toolSec = Math.max(0, (Date.now() - callStarts.get(event.toolCallId)) / 1000);
      } else {
        toolSec = 0;
      }
      if (event.toolCallId) callStarts.delete(event.toolCallId);

      const elapsedSec = Math.max(0, Math.floor((Date.now() - sessionStartMs) / 1000));
      const parts = [
        `tool=${toolSec.toFixed(1)}s`,
        `elapsed=${formatElapsed(elapsedSec)}`,
        ...(cpuTag ? [`cpu_limit=${cpuTag}`] : []),
        ...(memTag ? [`mem_limit=${memTag}`] : []),
      ];
      const footer = `[pi: ${parts.join(' | ')}]`;

      const nextContent = event.content.slice();
      let lastTextIdx = -1;
      for (let i = nextContent.length - 1; i >= 0; i--) {
        const item = nextContent[i];
        if (item?.type === 'text' && typeof item.text === 'string') {
          lastTextIdx = i;
          break;
        }
      }

      if (lastTextIdx >= 0) {
        const item = nextContent[lastTextIdx];
        nextContent[lastTextIdx] = {
          ...item,
          text: item.text.length > 0 ? `${item.text.replace(/\n$/, '')}\n${footer}` : footer,
        };
      } else {
        nextContent.push({ type: 'text', text: footer });
      }

      return {
        content: nextContent,
        ...(event.structuredContent !== undefined ? { structuredContent: event.structuredContent } : {}),
      };
    });
  }

  const compactRaw = process.env.PI_ROOM_COMPACT_THINKING;
  const compactLevel = compactRaw === undefined || compactRaw === '' ? 'low' : compactRaw.trim();
  const compactRank = THINKING_RANKS.indexOf(compactLevel);
  if (compactLevel === '0' || compactRank < 0) return;

  let savedThinking = null;
  const restoreThinking = () => {
    if (savedThinking !== null) {
      const restore = savedThinking;
      savedThinking = null;
      if (typeof pi.setThinkingLevel === 'function') {
        pi.setThinkingLevel(restore);
      }
    }
  };

  pi.on('session_before_compact', () => {
    if (typeof pi.getThinkingLevel !== 'function' || typeof pi.setThinkingLevel !== 'function') return;
    const cur = pi.getThinkingLevel();
    const curRank = THINKING_RANKS.indexOf(cur);
    if (savedThinking === null && cur && compactRank >= 0 && compactRank < curRank) {
      savedThinking = cur;
      pi.setThinkingLevel(compactLevel);
    }
  });

  pi.on('session_compact', restoreThinking);
  pi.on('session_compact_failed', restoreThinking);
  pi.on('turn_start', restoreThinking);
}
