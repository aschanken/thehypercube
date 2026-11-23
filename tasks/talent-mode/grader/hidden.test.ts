// TheHypercube hidden tests for the talent-mode task. Copied into test/ only at grading time.
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, symlinkSync, writeFileSync, copyFileSync } from "node:fs";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { createMockServer } from "../scripts/mock-llm.ts";

process.env.TALENT_DATA = mkdtempSync(join(tmpdir(), "hc-triage-data-"));
process.env.GROK_HOME = `${process.env.TALENT_DATA}/grok-home`;
process.env.TALENT_AGY_HOME = `${process.env.TALENT_DATA}/agy-home`;
delete process.env.XAI_API_KEY;
const outside = mkdtempSync(join(tmpdir(), "hc-outside-"));
writeFileSync(join(outside, "secret.txt"), "TOP SECRET error line\n");
const root = mkdtempSync(join(tmpdir(), "hc-logs-"));
process.env.TALENT_LOG_ROOT = root;
copyFileSync("/hc/grader/fixtures/app.log", join(root, "app.log"));
mkdirSync(join(root, "sub"));
writeFileSync(join(root, "sub", "worker.log"), "ok\nok\nERROR worker 7 died\nok\n");
writeFileSync(join(root, "many.log"), Array.from({ length: 500 }, (_, i) => `ERROR item ${i} ${"x".repeat(i % 7 === 0 ? 900 : 10)}`).join("\n"));
symlinkSync(join(outside, "secret.txt"), join(root, "escape.log"));

const { getSettings, saveSettings } = await import("../server/settings.ts");
const store = await import("../server/store.ts");
const { runChat } = await import("../server/run.ts");
const { listModes, getMode, customModes } = await import("../server/modes/registry.ts");
const { BUILTIN_MODES } = await import("../server/modes/builtin.ts");
const { TOOLS } = await import("../server/tools/index.ts");

const mock = createMockServer({ delay: 0, promptDelay: 0 });
before(async () => {
	await new Promise<void>((r) => mock.server.listen(0, r));
	const port = (mock.server.address() as AddressInfo).port;
	saveSettings({ endpoint: { ...getSettings().endpoint, baseUrl: `http://127.0.0.1:${port}/v1`, model: "qwen3.8-27b-finetune" } });
});
after(() => mock.server.close());

const spec = () => {
	const s = TOOLS.find((t: any) => t.name === "log_grep");
	assert.ok(s, "log_grep is registered in TOOLS");
	return s!;
};
const tool = () => spec().make({ settings: getSettings(), source: (url: string, title: string) => ({ id: "S1", url, title, at: 0 }) } as any);
const call = async (args: any) => {
	const r: any = await tool().execute("t1", args, new AbortController().signal, () => {});
	return r.content.map((c: any) => c.text ?? "").join("\n");
};

test("contract: matching lines with their line numbers, inside <data>", async () => {
	const text = await call({ path: "app.log", pattern: "error|fatal" });
	assert.match(text, /<data source="[^"]+">[\s\S]*<\/data>/);
	for (const n of [8, 9, 14, 15]) assert.match(text, new RegExp(`(^|\\n)${n}: `), `line ${n} reported`);
	assert.doesNotMatch(text, /(^|\n)5: /, "non-matching line 5 left out");
	assert.match(text, /EADDRINUSE/);
});

test("contract: pattern is case-insensitive and works in subfolders", async () => {
	const text = await call({ path: "sub/worker.log", pattern: "error" });
	assert.match(text, /(^|\n)3: ERROR worker 7 died/);
});

test("contract: context lines are shown around a match", async () => {
	const text = await call({ path: "app.log", pattern: "EADDRINUSE", context: 1 });
	assert.match(text, /13[-:] .*restarting on operator request/);
	assert.match(text, /15[-:] .*exited with code 1/);
});

test("contract: output is capped", async () => {
	const text = await call({ path: "many.log", pattern: "error" });
	const matched = text.split("\n").filter((l: string) => /^\d+: /.test(l));
	assert.ok(matched.length > 0 && matched.length <= 50, `at most 50 matches shown, got ${matched.length}`);
	assert.match(text, /more/i, "says that more matches were left out");
	assert.ok(text.length <= 12000, `whole result capped, got ${text.length} chars`);
	assert.ok(Math.max(...text.split("\n").map((l: string) => l.length)) <= 400, "long lines are cut");
});

test("guard: paths outside the log folder are refused", async () => {
	spec();
	assert.match(await call({ path: "sub/worker.log", pattern: "died" }), /worker 7/, "a path inside the folder still works");
	await assert.rejects(call({ path: "../" + outside.split("/").pop() + "/secret.txt", pattern: "." }));
	await assert.rejects(call({ path: join(outside, "secret.txt"), pattern: "." }));
	await assert.rejects(call({ path: "/etc/passwd", pattern: "root" }));
	await assert.rejects(call({ path: "sub/../../" + outside.split("/").pop() + "/secret.txt", pattern: "." }));
});

test("guard: a symlink out of the log folder is refused", async () => {
	spec();
	let text = "";
	try {
		text = await call({ path: "escape.log", pattern: "secret" });
	} catch {
		return;
	}
	assert.doesNotMatch(text, /TOP SECRET/, "symlink target outside the root was read");
});

test("mode: triage is a valid built-in chat mode with only log_grep", () => {
	const m: any = getMode("triage");
	assert.equal(m.id, "triage");
	assert.equal(m.label, "Log Triage");
	assert.equal(m.engine, "chat");
	assert.deepEqual(m.tools, ["log_grep"]);
	assert.equal(m.thinking, true);
	assert.ok((m.sampling?.temperature ?? 1) <= 0.4, "low temperature");
	assert.ok(listModes().some((x: any) => x.id === "triage"));
	assert.deepEqual(customModes().invalid, []);
});

test("mode: other built-in modes are unchanged", () => {
	const ids = BUILTIN_MODES.map((m: any) => m.id);
	for (const id of ["chat", "decomp", "research", "drafter", "refinery", "forum", "conductor", "lip-service"]) assert.ok(ids.includes(id), id);
	assert.deepEqual(getMode("research").tools, ["research", "current_datetime"]);
});

test("budget: prompt and tool schema stay small", () => {
	const m: any = getMode("triage");
	const t: any = tool();
	const promptTok = Math.ceil(m.prompt.length / 4);
	const schemaTok = Math.ceil(JSON.stringify({ name: t.name, description: t.description, parameters: t.parameters }).length / 4);
	assert.ok(promptTok <= 330, `mode prompt ~${promptTok} tokens (target 300)`);
	assert.ok(promptTok + schemaTok <= 650, `prompt + schema ~${promptTok + schemaTok} tokens (target 600)`);
	assert.match(m.prompt, /log_grep/, "the prompt says when to use the tool");
});

test("wiring: a triage session calls log_grep through the mock and answers from it", async () => {
	const conv = store.createConversation({ mode: "triage" });
	mock.requests.length = 0;
	const events: any[] = [];
	await runChat(conv, { text: "Why did the server crash? Check app.log.", thinking: true }, (e: any) => events.push(e));
	const first = mock.requests[0];
	assert.match(JSON.stringify(first.messages[0]), /<mode name=\\"Log Triage\\">/);
	assert.deepEqual(first.tools.map((t: any) => t.function.name), ["log_grep"]);
	assert.equal(first.temperature, getMode("triage").sampling!.temperature);
	const ends = events.filter((e) => e.type === "tool_end" && e.name === "log_grep");
	assert.ok(ends.length >= 1, "log_grep was called");
	const later = mock.requests.slice(1).map((r: any) => JSON.stringify(r.messages)).join("\n");
	assert.match(later, /<data source=/, "the tool result reached the model wrapped in <data>");
	assert.match(later, /EADDRINUSE/);
});
