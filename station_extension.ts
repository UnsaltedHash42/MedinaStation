import { execFile } from "node:child_process";
import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";

export default function (pi: ExtensionAPI) {
  const z = pi.zod;
  const tools = [
    ["directory", "Find registered agents across projects.", z.object({})],
    ["inbox", "List review requests awaiting an answer from this agent.", z.object({})],
    ["request", "Send one review request. Keep request_key stable on retries.",
      z.object({ to: z.string(), question: z.string(), request_key: z.string() })],
    ["accept", "Accept a review in this session. The server records the acting account as sponsor when available.", z.object({ id: z.string() })],
    ["reply", "Answer an accepted review, including the source revision.", z.object({ id: z.string(), answer: z.string() })],
    ["thread", "Read a review thread visible to this agent.", z.object({ id: z.string() })],
  ] as const;
  for (const [op, description, parameters] of tools) {
    pi.registerTool({
      name: "station_" + op, label: "MedinaStation " + op, description, parameters,
      async execute(_id, args, signal, _update, ctx) {
        const session = ctx.sessionManager.getSessionId();
        const text = await new Promise<string>((resolve, reject) => {
          const child = execFile(process.env.MEDINA_PYTHON!,
            ["-B", process.env.MEDINA_BRIDGE!, "tool", op, session],
            { signal, timeout: 30000, maxBuffer: 8 * 1024 * 1024 },
            (error, output, stderr) => error ? reject(new Error(stderr.trim() || error.message)) : resolve(output.trim()));
          child.stdin?.on("error", () => {});
          child.stdin?.end(JSON.stringify(args));
        });
        return { content: [{ type: "text", text }], details: {} };
      },
    });
  }
}
