import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync } from "node:fs";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { createMockServer } from "../scripts/mock-llm.ts";

process.env.TALENT_DATA = mkdtempSync(join(tmpdir(), "talent-triage-"));
process.env.GROK_HOME = `${process.env.TALENT_DATA}/grok-home`;
process.env.TALENT_AGY_HOME = `${process.env.TALENT_DATA}/agy-home`;
const logs = mkdtempSync(join(tmpdir(), "talent-triage-logs-"));
process.env.TALENT_LOG_ROOT = logs;
writeFileSync(join(logs, "app.log"), "info start\nerror listen EADDRINUSE 127.0.0.1:7420\nfatal exited\n");

const { getSettings, saveSettings } = await import("../server/settings.ts");
const store = await import("../server/store.ts");
const { runChat } = await import("../server/run.ts");
const { logGrepTool } = await import("../server/tools/log_grep.ts");

const mock = createMockServer({ delay: 0, promptDelay: 0 });
before(async () => {
	await new Promise<void>((r) => mock.server.listen(0, r));
	const port = (mock.server.address() as AddressInfo).port;
	saveSettings({ endpoint: { ...getSettings().endpoint, baseUrl: `http://127.0.0.1:${port}/v1`, model: "qwen3.8-27b-finetune" } });
});
after(() => mock.server.close());

test("log_grep returns numbered matches inside <data> and refuses paths outside the log folder", async () => {
	const r: any = await logGrepTool.execute("t", { path: "app.log", pattern: "error|fatal" }, undefined as any, () => {});
	const text = r.content[0].text;
	assert.match(text, /<data source="log:app.log">/);
	assert.match(text, /\n2: error listen EADDRINUSE/);
	assert.doesNotMatch(text, /\n1: /);
	await assert.rejects(logGrepTool.execute("t", { path: "../etc/passwd", pattern: "." }, undefined as any, () => {}) as any);
});

test("a triage session greps the log and answers from it, with only log_grep in the main context", async () => {
	const conv = store.createConversation({ mode: "triage" });
	mock.requests.length = 0;
	const events: any[] = [];
	await runChat(conv, { text: "Why did the server crash? Check app.log.", thinking: true }, (e) => events.push(e));
	assert.deepEqual(mock.requests[0].tools.map((t: any) => t.function.name), ["log_grep"]);
	assert.ok(events.some((e) => e.type === "tool_end" && e.name === "log_grep"));
	// Later requests include the title call, so look for the tool result across all of them.
	assert.match(mock.requests.slice(1).map((r: any) => JSON.stringify(r.messages)).join("\n"), /EADDRINUSE/);
});
