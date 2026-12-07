const THINKING_RANKS = ['off', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max'];

export default function (pi) {
  const raw = process.env.PI_ROOM_BASH_TIMEOUT;
  const fallback = raw === undefined || raw === '' ? 300 : Number(raw);
  if (Number.isFinite(fallback) && fallback > 0) {
    pi.on('tool_call', (event) => {
      if (event?.toolName === 'bash' && event.input && typeof event.input === 'object' && event.input.timeout == null) {
        event.input.timeout = fallback;
      }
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
