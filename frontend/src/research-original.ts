import { safeUrl } from "./dom";

export class ResearchStartError extends Error {
  constructor(message: string, readonly preflightRejected: boolean) { super(message); }
}

export async function readResearchOriginal(
  file: File, fields: { origin: string; license: string; lines: string; purpose: string }, encode: (bytes: Uint8Array) => string,
): Promise<{ bytes: Uint8Array; evidence: Record<string, unknown> }> {
  if (!file.size || file.size > 2.5 * 1024 * 1024) throw Error("请选择 2.5 MiB 内的非空原件。");
  const locator = fields.lines.trim(), [first, last = first] = locator.split("-").map(Number);
  const declared = fields.origin.trim(), url = safeUrl(declared) ?? (/^(?:urn|local):[^\s]+$/.test(declared) ? declared : null);
  const licenseNote = fields.license.trim(), claim = fields.purpose.trim();
  if (!url || !licenseNote || !claim || !Number.isSafeInteger(first) || !Number.isSafeInteger(last) || first < 1 || last < first || last - first >= 256)
    throw Error("请填写出处、使用说明、核对目的和最多 256 行的原件选区。");
  const bytes = new Uint8Array(await file.arrayBuffer());
  let text: string;
  try { text = new TextDecoder("utf-8", { fatal: true }).decode(bytes); }
  catch { throw Error("随附原件必须是 UTF-8 文本。"); }
  if (last > text.split(/\r\n?|\n/).length) throw Error("选区超出了原件实际行数。");
  const evidence = { sources: [{ id: "run-original", file_name: file.name, bytes_base64: encode(bytes), url, media_type: "text/plain", license_note: licenseNote }],
    selections: [{ id: "run-selection", source_id: "run-original", locator: { kind: "text_lines", value: locator }, claim }], remaining_questions: [] };
  return { bytes, evidence };
}
