const SVG_NS = "http://www.w3.org/2000/svg";

export type IconName =
  | "inbox"
  | "sparkles"
  | "trending-up"
  | "layers"
  | "search"
  | "command"
  | "sun"
  | "moon"
  | "sidebar"
  | "refresh"
  | "check"
  | "check-circle"
  | "x"
  | "rotate-ccw"
  | "alert-triangle"
  | "file-text"
  | "code"
  | "chevron-right"
  | "chevron-down"
  | "maximize"
  | "columns"
  | "sliders"
  | "shield-check"
  | "terminal"
  | "copy"
  | "external-link"
  | "play"
  | "filter"
  | "arrow-right"
  | "message-square"
  | "brand";

interface ShapeDef {
  tag: "path" | "circle" | "rect" | "line" | "polyline";
  attrs: Record<string, string>;
}

const ICON_SHAPES: Record<IconName, ShapeDef[]> = {
  brand: [
    { tag: "rect", attrs: { x: "2", y: "2", width: "12", height: "12", rx: "3" } },
    { tag: "path", attrs: { d: "M5.5 10.5L8 5.2L10.5 10.5" } },
    { tag: "line", attrs: { x1: "6.3", y1: "8.8", x2: "9.7", y2: "8.8" } },
  ],
  inbox: [
    { tag: "polyline", attrs: { points: "13.5 9.5 10.5 9.5 9.5 11.5 6.5 11.5 5.5 9.5 2.5 9.5" } },
    { tag: "path", attrs: { d: "M3.8 4.2L2.5 9.5V12.5C2.5 13.05 2.95 13.5 3.5 13.5H12.5C13.05 13.5 13.5 13.05 13.5 12.5V9.5L12.2 4.2C12.02 3.5 11.4 3 10.68 3H5.32C4.6 3 3.98 3.5 3.8 4.2Z" } },
  ],
  sparkles: [
    { tag: "path", attrs: { d: "M8 2.2L9.2 5.8L12.8 7L9.2 8.2L8 11.8L6.8 8.2L3.2 7L6.8 5.8L8 2.2Z" } },
    { tag: "line", attrs: { x1: "12.8", y1: "2.5", x2: "12.8", y2: "4.5" } },
    { tag: "line", attrs: { x1: "11.8", y1: "3.5", x2: "13.8", y2: "3.5" } },
    { tag: "line", attrs: { x1: "3.2", y1: "11.5", x2: "3.2", y2: "13.5" } },
    { tag: "line", attrs: { x1: "2.2", y1: "12.5", x2: "4.2", y2: "12.5" } },
  ],
  "trending-up": [
    { tag: "polyline", attrs: { points: "14 4.5 9.2 9.3 6.5 6.6 2 11.1" } },
    { tag: "polyline", attrs: { points: "10.5 4.5 14 4.5 14 8" } },
  ],
  layers: [
    { tag: "polyline", attrs: { points: "8 2 14 5.2 8 8.4 2 5.2 8 2" } },
    { tag: "polyline", attrs: { points: "2 8.2 8 11.4 14 8.2" } },
    { tag: "polyline", attrs: { points: "2 11.2 8 14.4 14 11.2" } },
  ],
  search: [
    { tag: "circle", attrs: { cx: "7", cy: "7", r: "4.5" } },
    { tag: "line", attrs: { x1: "10.3", y1: "10.3", x2: "13.8", y2: "13.8" } },
  ],
  command: [
    { tag: "path", attrs: { d: "M5.5 5.5H4A1.5 1.5 0 1 1 5.5 4V12A1.5 1.5 0 1 1 4 10.5H12A1.5 1.5 0 1 1 10.5 12V4A1.5 1.5 0 1 1 12 5.5H5.5Z" } },
  ],
  sun: [
    { tag: "circle", attrs: { cx: "8", cy: "8", r: "3" } },
    { tag: "line", attrs: { x1: "8", y1: "1.8", x2: "8", y2: "3" } },
    { tag: "line", attrs: { x1: "8", y1: "13", x2: "8", y2: "14.2" } },
    { tag: "line", attrs: { x1: "1.8", y1: "8", x2: "3", y2: "8" } },
    { tag: "line", attrs: { x1: "13", y1: "8", x2: "14.2", y2: "8" } },
    { tag: "line", attrs: { x1: "3.6", y1: "3.6", x2: "4.5", y2: "4.5" } },
    { tag: "line", attrs: { x1: "11.5", y1: "11.5", x2: "12.4", y2: "12.4" } },
    { tag: "line", attrs: { x1: "12.4", y1: "3.6", x2: "11.5", y2: "4.5" } },
    { tag: "line", attrs: { x1: "4.5", y1: "11.5", x2: "3.6", y2: "12.4" } },
  ],
  moon: [
    { tag: "path", attrs: { d: "M13.2 9.8A5.4 5.4 0 0 1 6.2 2.8A5.5 5.5 0 1 0 13.2 9.8Z" } },
  ],
  sidebar: [
    { tag: "rect", attrs: { x: "2", y: "2.5", width: "12", height: "11", rx: "2" } },
    { tag: "line", attrs: { x1: "6", y1: "2.5", x2: "6", y2: "13.5" } },
  ],
  refresh: [
    { tag: "path", attrs: { d: "M13.5 4.5V7.5H10.5" } },
    { tag: "path", attrs: { d: "M13.2 7.5A5.3 5.3 0 1 0 11.7 11.8" } },
  ],
  check: [
    { tag: "polyline", attrs: { points: "3.2 8.4 6.5 11.6 13 4.6" } },
  ],
  "check-circle": [
    { tag: "circle", attrs: { cx: "8", cy: "8", r: "5.8" } },
    { tag: "polyline", attrs: { points: "5.4 8.2 7.2 10 10.8 6.2" } },
  ],
  x: [
    { tag: "line", attrs: { x1: "4", y1: "4", x2: "12", y2: "12" } },
    { tag: "line", attrs: { x1: "12", y1: "4", x2: "4", y2: "12" } },
  ],
  "rotate-ccw": [
    { tag: "polyline", attrs: { points: "2.5 4.5 2.5 7.5 5.5 7.5" } },
    { tag: "path", attrs: { d: "M3.2 7.5A5.2 5.2 0 1 1 4.5 11.7" } },
  ],
  "alert-triangle": [
    { tag: "path", attrs: { d: "M7.1 2.8L2.2 11.6C1.85 12.22 2.3 13 3.02 13H12.98C13.7 13 14.15 12.22 13.8 11.6L8.9 2.8C8.54 2.15 7.46 2.15 7.1 2.8Z" } },
    { tag: "line", attrs: { x1: "8", y1: "6.2", x2: "8", y2: "8.8" } },
    { tag: "line", attrs: { x1: "8", y1: "10.8", x2: "8.01", y2: "10.8" } },
  ],
  "file-text": [
    { tag: "path", attrs: { d: "M4 2.2H9.5L12.5 5.2V13.2C12.5 13.55 12.2 13.8 11.8 13.8H4C3.65 13.8 3.4 13.55 3.4 13.2V2.8C3.4 2.45 3.65 2.2 4 2.2Z" } },
    { tag: "polyline", attrs: { points: "9.4 2.3 9.4 5.3 12.4 5.3" } },
    { tag: "line", attrs: { x1: "5.5", y1: "8.2", x2: "10.4", y2: "8.2" } },
    { tag: "line", attrs: { x1: "5.5", y1: "10.8", x2: "8.8", y2: "10.8" } },
  ],
  code: [
    { tag: "polyline", attrs: { points: "5.5 4.8 2.3 8 5.5 11.2" } },
    { tag: "polyline", attrs: { points: "10.5 4.8 13.7 8 10.5 11.2" } },
    { tag: "line", attrs: { x1: "9", y1: "3.5", x2: "7", y2: "12.5" } },
  ],
  "chevron-right": [
    { tag: "polyline", attrs: { points: "6 3.8 10.2 8 6 12.2" } },
  ],
  "chevron-down": [
    { tag: "polyline", attrs: { points: "3.8 6 8 10.2 12.2 6" } },
  ],
  maximize: [
    { tag: "polyline", attrs: { points: "9.8 2.5 13.5 2.5 13.5 6.2" } },
    { tag: "polyline", attrs: { points: "6.2 13.5 2.5 13.5 2.5 9.8" } },
    { tag: "line", attrs: { x1: "13.3", y1: "2.7", x2: "9.2", y2: "6.8" } },
    { tag: "line", attrs: { x1: "2.7", y1: "13.3", x2: "6.8", y2: "9.2" } },
  ],
  columns: [
    { tag: "rect", attrs: { x: "2", y: "2.8", width: "12", height: "10.4", rx: "1.8" } },
    { tag: "line", attrs: { x1: "8", y1: "2.8", x2: "8", y2: "13.2" } },
  ],
  sliders: [
    { tag: "line", attrs: { x1: "2.5", y1: "4.5", x2: "13.5", y2: "4.5" } },
    { tag: "line", attrs: { x1: "2.5", y1: "8", x2: "13.5", y2: "8" } },
    { tag: "line", attrs: { x1: "2.5", y1: "11.5", x2: "13.5", y2: "11.5" } },
    { tag: "circle", attrs: { cx: "5.5", cy: "4.5", r: "1.3" } },
    { tag: "circle", attrs: { cx: "10.5", cy: "8", r: "1.3" } },
    { tag: "circle", attrs: { cx: "6.5", cy: "11.5", r: "1.3" } },
  ],
  "shield-check": [
    { tag: "path", attrs: { d: "M8 2L13 4.2V7.8C13 10.8 10.9 13.2 8 14C5.1 13.2 3 10.8 3 7.8V4.2L8 2Z" } },
    { tag: "polyline", attrs: { points: "5.8 8 7.4 9.6 10.4 6.4" } },
  ],
  terminal: [
    { tag: "polyline", attrs: { points: "3 5 6.2 8 3 11" } },
    { tag: "line", attrs: { x1: "7.8", y1: "11", x2: "13", y2: "11" } },
  ],
  copy: [
    { tag: "rect", attrs: { x: "5.5", y: "5.5", width: "8", height: "8", rx: "1.5" } },
    { tag: "path", attrs: { d: "M3.5 10.5H3C2.6 10.5 2.3 10.2 2.3 9.8V3C2.3 2.6 2.6 2.3 3 2.3H9.8C10.2 2.3 10.5 2.6 10.5 3V3.5" } },
  ],
  "external-link": [
    { tag: "path", attrs: { d: "M10 2.5H13.5V6" } },
    { tag: "line", attrs: { x1: "7.2", y1: "8.8", x2: "13.4", y2: "2.6" } },
    { tag: "path", attrs: { d: "M12.5 9V12.5C12.5 13.05 12.05 13.5 11.5 13.5H3.5C2.95 13.5 2.5 13.05 2.5 12.5V4.5C2.5 3.95 2.95 3.5 3.5 3.5H7" } },
  ],
  play: [
    { tag: "path", attrs: { d: "M4.5 3.2L12.5 8L4.5 12.8V3.2Z" } },
  ],
  filter: [
    { tag: "path", attrs: { d: "M2.5 3.5H13.5L9.4 8.3V12.2L6.6 13.4V8.3L2.5 3.5Z" } },
  ],
  "arrow-right": [
    { tag: "line", attrs: { x1: "2.8", y1: "8", x2: "13", y2: "8" } },
    { tag: "polyline", attrs: { points: "9.2 4.2 13 8 9.2 11.8" } },
  ],
  "message-square": [
    { tag: "path", attrs: { d: "M13.5 10.2C13.5 10.75 13.05 11.2 12.5 11.2H5.2L2.5 13.8V3.5C2.5 2.95 2.95 2.5 3.5 2.5H12.5C13.05 2.5 13.5 2.95 13.5 3.5V10.2Z" } },
  ],
};

export function svgIcon(name: IconName, size = 16, extraClass = ""): SVGSVGElement {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("width", String(size));
  svg.setAttribute("height", String(size));
  svg.setAttribute("viewBox", "0 0 16 16");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.75");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", extraClass ? "ar-svg " + extraClass : "ar-svg");

  const shapes = ICON_SHAPES[name] || ICON_SHAPES.code;
  shapes.forEach((shape) => {
    const node = document.createElementNS(SVG_NS, shape.tag);
    Object.entries(shape.attrs).forEach(([k, v]) => {
      node.setAttribute(k, v);
    });
    svg.appendChild(node);
  });
  return svg;
}
