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

export async function readProjectPrivate(file: File, selected: string, encode: (bytes: Uint8Array) => string, autoPassages = false) {
  if (!/\.(txt|md)$/i.test(file.name) || file.name.length > 100 || /[\\/:<>"|?*\u0000-\u001f]/.test(file.name))
    throw Error("私密资料请使用 .txt 或 .md 文件，文件名最长 100 个字符。");
  if (!file.size || file.size > 16 * 1024) throw Error("私密资料须为 16 KiB 内的非空文本。");
  const bytes = new Uint8Array(await file.arrayBuffer());
  let content: string;
  try { content = new TextDecoder("utf-8", { fatal: true }).decode(bytes); }
  catch { throw Error("私密资料须使用 UTF-8 编码。"); }
  if (!content.trim() || content.includes("\u0000")) throw Error("私密资料须包含可读取的文本。");
  if (autoPassages && !selected.trim()) return { file_name: file.name, bytes_base64: encode(bytes) };
  const rows = content.split(/\r\n|[\n\r\v\f\u001c-\u001e\u0085\u2028\u2029]/);
  if (rows.at(-1) === "") rows.pop();
  const value = selected.trim() || (rows.length === 1 ? "1" : "1-" + rows.length);
  if (!/^[1-9]\d*(?:-[1-9]\d*)?$/.test(value)) throw Error("请填写行号或连续行号范围，例如 2-4。");
  const [first, last = first] = value.split("-").map(Number);
  if (last < first || last > rows.length || last - first >= 256)
    throw Error(`文件共 ${rows.length} 行，请选择其中最多 256 行。`);
  return { file_name: file.name, bytes_base64: encode(bytes), locator: { kind: "text_lines", value } };
}
