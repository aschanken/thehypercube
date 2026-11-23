import { existsSync, readFileSync, realpathSync, statSync } from "node:fs";
import { isAbsolute, relative, resolve, sep } from "node:path";
import type { AgentTool } from "@earendil-works/pi-agent-core";
import { Type } from "typebox";

const MAX_MATCHES = 50;
const MAX_LINE = 300;
const MAX_CONTEXT = 3;

/** Read at call time, so tests and operators can point it elsewhere without a restart. */
export function logRoot(): string {
	return resolve(process.env.TALENT_LOG_ROOT ?? "logs");
}

/** The real path of a log inside the log root. Symlinks are followed first, so one can't lead out. */
export function resolveLog(path: string): string {
	const root = realpathSync(logRoot());
	const target = resolve(root, path);
	if (!existsSync(target)) throw new Error(`No log at ${path} under the log folder.`);
	const real = realpathSync(target);
	const rel = relative(root, real);
	if (rel === ".." || rel.startsWith(`..${sep}`) || isAbsolute(rel)) throw new Error(`Refused: ${path} is outside the log folder.`);
	if (!statSync(real).isFile()) throw new Error(`${path} is not a file.`);
	return real;
}

const cut = (s: string) => (s.length > MAX_LINE ? `${s.slice(0, MAX_LINE)} …[cut]` : s);

export const logGrepTool: AgentTool<any> = {
	name: "log_grep",
	label: "Log grep",
	description: "Search a log file under the log folder for a case-insensitive regex. Returns only matching lines with line numbers (and optional context). Use it before answering any question about a failure.",
	parameters: Type.Object({
		path: Type.String({ description: "Log file path relative to the log folder, e.g. app.log" }),
		pattern: Type.String({ description: "Case-insensitive regex, e.g. error|fatal|fail" }),
		context: Type.Optional(Type.Integer({ minimum: 0, maximum: MAX_CONTEXT, description: "Lines of context around each match (0-3)" })),
	}),
	execute: async (_id, raw) => {
		const { path, pattern, context = 0 } = raw as { path: string; pattern: string; context?: number };
		const file = resolveLog(path);
		let re: RegExp;
		try {
			re = new RegExp(pattern, "i");
		} catch {
			throw new Error(`Bad pattern: ${pattern}`);
		}
		const lines = readFileSync(file, "utf8").split(/\r?\n/);
		const ctx = Math.max(0, Math.min(MAX_CONTEXT, Math.trunc(context)));
		const hits: number[] = [];
		lines.forEach((l, i) => re.test(l) && hits.push(i));
		const shown = hits.slice(0, MAX_MATCHES);
		const out: string[] = [];
		let last = -1;
		for (const h of shown) {
			for (let i = Math.max(0, h - ctx, last + 1); i <= Math.min(lines.length - 1, h + ctx); i++) {
				if (i > last + 1 && out.length) out.push("…");
				out.push(`${i + 1}${i === h || hits.includes(i) ? ":" : "-"} ${cut(lines[i])}`);
				last = i;
			}
		}
		const more = hits.length - shown.length;
		const head = `${hits.length} matching line(s) in ${path} (${lines.length} lines).`;
		const tail = more > 0 ? `\n${more} more matches not shown; narrow the pattern.` : "";
		const text = `${head}\n<data source="log:${path}">\n${out.join("\n")}\n</data>${tail}`;
		return { content: [{ type: "text", text }], details: { path, pattern, matches: hits.length, shown: shown.length } };
	},
};
