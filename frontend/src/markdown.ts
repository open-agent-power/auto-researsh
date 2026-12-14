import { el, safeUrl } from "./dom";

function appendInlineMarkdown(parent: HTMLElement, text: string): void {
  const tokenRe = /(`[^`]+`|\*\*[^*]+\*\*|\[[^\]]+\]\([^)]+\))/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = tokenRe.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parent.append(document.createTextNode(text.slice(lastIndex, match.index)));
    }
    const token = match[0];
    if (token.startsWith("`") && token.endsWith("`")) {
      parent.append(el("code", "ar-md-code-inline", token.slice(1, -1)));
    } else if (token.startsWith("**") && token.endsWith("**")) {
      parent.append(el("strong", "", token.slice(2, -2)));
    } else if (token.startsWith("[")) {
      const splitIdx = token.indexOf("](");
      const label = splitIdx > 0 ? token.slice(1, splitIdx) : token;
      const hrefRaw = splitIdx > 0 ? token.slice(splitIdx + 2, -1) : "";
      const safe = safeUrl(hrefRaw);
      if (safe) {
        const a = el("a", "ar-md-link", label);
        a.href = safe;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        parent.append(a);
      } else {
        parent.append(document.createTextNode(label));
      }
    }
    lastIndex = tokenRe.lastIndex;
  }

  if (lastIndex < text.length) {
    parent.append(document.createTextNode(text.slice(lastIndex)));
  }
}

function stripFrontmatter(raw: string): { meta: Array<[string, string]>; body: string } {
  const normalized = raw.replace(/\r\n?/g, "\n");
  if (!normalized.startsWith("---\n")) {
    return { meta: [], body: normalized };
  }
  const endIdx = normalized.indexOf("\n---\n", 4);
  if (endIdx === -1) {
    return { meta: [], body: normalized };
  }
  const fmRaw = normalized.slice(4, endIdx);
  const meta: Array<[string, string]> = [];
  fmRaw.split("\n").forEach((line) => {
    const colon = line.indexOf(":");
    if (colon > 0) {
      const k = line.slice(0, colon).trim();
      const v = line.slice(colon + 1).trim();
      if (k && v) meta.push([k, v]);
    }
  });
  return { meta, body: normalized.slice(endIdx + 5) };
}

export function renderMarkdownDocument(rawText: string): HTMLElement {
  const root = el("div", "ar-md");
  const { meta, body } = stripFrontmatter(rawText);

  if (meta.length) {
    const fm = el("div", "ar-md-frontmatter");
    const keepKeys = ["id", "asset_type", "vertical", "status", "updated"];
    meta
      .filter(([k]) => keepKeys.includes(k))
      .forEach(([k, v]) => {
        const chip = el("span", "ar-pill ar-mono", k + ": " + v);
        fm.append(chip);
      });
    if (fm.childElementCount > 0) root.append(fm);
  }

  const lines = body.split("\n");
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i++;
      continue;
    }

    if (trimmed.startsWith("```")) {
      const lang = trimmed.slice(3).trim();
      const codeLines: string[] = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        codeLines.push(lines[i]);
        i++;
      }
      if (i < lines.length) i++;
      const preWrap = el("div", "ar-md-pre-wrap");
      if (lang) preWrap.append(el("span", "ar-md-lang ar-mono", lang));
      const pre = el("pre", "ar-code-pre", codeLines.join("\n"));
      preWrap.append(pre);
      root.append(preWrap);
      continue;
    }

    if (/^---+$/.test(trimmed) || /^\*\*\*+$/.test(trimmed)) {
      root.append(el("hr", "ar-md-hr"));
      i++;
      continue;
    }

    const headingMatch = /^(#{1,4})\s+(.+)$/.exec(trimmed);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const tag = level === 1 ? "h2" : level === 2 ? "h3" : "h4";
      const h = el(tag, "ar-md-h" + String(level));
      appendInlineMarkdown(h, headingMatch[2]);
      root.append(h);
      i++;
      continue;
    }

    if (trimmed.startsWith(">")) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith(">")) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ""));
        i++;
      }
      const bq = el("blockquote", "ar-md-quote");
      appendInlineMarkdown(bq, quoteLines.join(" "));
      root.append(bq);
      continue;
    }

    if (trimmed.includes("|") && i + 1 < lines.length && /^\s*\|?[\s:-]+\|[\s|:-]*$/.test(lines[i + 1])) {
      const parseRow = (rowStr: string): string[] =>
        rowStr
          .trim()
          .replace(/^\|/, "")
          .replace(/\|$/, "")
          .split("|")
          .map((c) => c.trim());

      const headers = parseRow(line);
      i += 2;
      const tableWrap = el("div", "ar-md-table-wrap");
      const table = document.createElement("table");
      table.className = "ar-md-table";
      const thead = document.createElement("thead");
      const trH = document.createElement("tr");
      headers.forEach((cell) => {
        const th = document.createElement("th");
        appendInlineMarkdown(th, cell);
        trH.append(th);
      });
      thead.append(trH);
      const tbody = document.createElement("tbody");
      while (i < lines.length && lines[i].trim().includes("|")) {
        const rowCells = parseRow(lines[i]);
        const tr = document.createElement("tr");
        headers.forEach((_, idx) => {
          const td = document.createElement("td");
          appendInlineMarkdown(td, rowCells[idx] || "");
          tr.append(td);
        });
        tbody.append(tr);
        i++;
      }
      table.append(thead, tbody);
      tableWrap.append(table);
      root.append(tableWrap);
      continue;
    }

    if (/^[-*+]\s+/.test(trimmed)) {
      const ul = el("ul", "ar-md-list");
      while (i < lines.length && /^[-*+]\s+/.test(lines[i].trim())) {
        const li = document.createElement("li");
        appendInlineMarkdown(li, lines[i].trim().replace(/^[-*+]\s+/, ""));
        ul.append(li);
        i++;
      }
      root.append(ul);
      continue;
    }

    if (/^\d+\.\s+/.test(trimmed)) {
      const ol = el("ol", "ar-md-list");
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        const li = document.createElement("li");
        appendInlineMarkdown(li, lines[i].trim().replace(/^\d+\.\s+/, ""));
        ol.append(li);
        i++;
      }
      root.append(ol);
      continue;
    }

    const paraLines: string[] = [trimmed];
    i++;
    while (
      i < lines.length &&
      lines[i].trim() !== "" &&
      !lines[i].trim().startsWith("#") &&
      !lines[i].trim().startsWith("```") &&
      !lines[i].trim().startsWith(">") &&
      !/^[-*+]\s+/.test(lines[i].trim()) &&
      !/^\d+\.\s+/.test(lines[i].trim())
    ) {
      paraLines.push(lines[i].trim());
      i++;
    }
    const p = el("p", "ar-md-p");
    appendInlineMarkdown(p, paraLines.join(" "));
    root.append(p);
  }

  return root;
}
