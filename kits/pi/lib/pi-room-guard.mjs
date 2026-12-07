export default function (pi) {
  const raw = process.env.PI_ROOM_BASH_TIMEOUT;
  const fallback = raw === undefined || raw === '' ? 300 : Number(raw);
  if (!Number.isFinite(fallback) || fallback <= 0) return;
  pi.on('tool_call', (event) => {
    if (event?.toolName === 'bash' && event.input && typeof event.input === 'object' && event.input.timeout == null) {
      event.input.timeout = fallback;
    }
  });
}
