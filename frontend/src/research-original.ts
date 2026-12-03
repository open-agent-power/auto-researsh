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

export async function readProjectPrivate(file: File, selected: string, encode: (bytes: Uint8Array) => string, autoPassages = false, pdfEnabled = false) {
  if (file.name.length > 100 || /[\\/:<>"|?*\u0000-\u001f]/.test(file.name))
    throw Error("请使用不含路径且最多 100 个字符的私密文件名。");
  if (/\.pdf$/i.test(file.name)) {
    if (!pdfEnabled) throw Error("此资料入口目前不支持 PDF。");
    if (!file.size || file.size > 128 * 1024) throw Error("私密 PDF 须为 128 KiB 内的非空文件。");
    const value = selected.trim(), page = /^([1-9]\d?)(?::(0|[1-9]\d{0,5})-([1-9]\d{0,5}))?$/.exec(value);
    if (value && (!page || Number(page[1]) > 16 || page[2] !== undefined && Number(page[2]) >= Number(page[3])))
      throw Error("请选择 1 至 16 的物理页码，可附页内字符范围，例如 2:0-15。");
    const bytes = new Uint8Array(await file.arrayBuffer());
    return { file_name: file.name, bytes_base64: encode(bytes), ...(value ? { locator: { kind: "pdf_page", value } } : {}) };
  }
  if (!/\.(txt|md)$/i.test(file.name)) throw Error("请上传此入口支持的私密资料格式。");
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

export async function readProjectPrivateFiles(files: File[], selected: string, encode: (bytes: Uint8Array) => string, autoPassages: boolean, pdf: boolean, limit: number) {
  if (files.length === 1) return readProjectPrivate(files[0], selected, encode, autoPassages, pdf);
  if (files.length < 2 || files.length > limit || files.some(file => !/\.(txt|md)$/i.test(file.name)))
    throw Error("多份私密资料可选择 2 至 " + String(limit) + " 个文本或 Markdown 文件。");
  if (files.reduce((n, file) => n + file.size, 0) > 16384) throw Error("多份私密文本合计不能超过 16 KiB。");
  const documents = await Promise.all(files.map(file => readProjectPrivate(file, "", encode, true)));
  if (new Set(documents.map(doc => doc.file_name.toLowerCase())).size !== documents.length
      || new Set(documents.map(doc => doc.bytes_base64)).size !== documents.length) throw Error("请选择名称和原文均不重复的私密文件。");
  return { documents };
}
