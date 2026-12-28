// Seeds a Talent data folder with one Log Triage conversation, played on the mock model, for the screenshot.
// Prints the conversation id last, or nothing when the mode does not run (the shot then shows the home page).
const T = "/workspace/talent";
const { getSettings, saveSettings } = await import(`${T}/server/settings.ts`);
const store = await import(`${T}/server/store.ts`);
const { runChat } = await import(`${T}/server/run.ts`);
saveSettings({ endpoint: { ...getSettings().endpoint, baseUrl: "http://127.0.0.1:1234/v1", model: "qwen3.8-27b-finetune" } });
try {
	const conv = store.createConversation({ mode: "triage" as any });
	await runChat(conv, { text: "Why did the server crash? Check app.log.", thinking: true } as any, () => {});
	await new Promise((r) => setTimeout(r, 1500)); // the title is named after the reply
	console.log(conv.id);
} catch (e) {
	console.error(`triage did not run: ${e}`);
	console.log("");
}
process.exit(0);
