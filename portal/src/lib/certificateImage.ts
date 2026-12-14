/** A certificate as an image (D-15.86): drawn as SVG from the same words the
page shows, then rasterised to PNG in the browser. No library and no upload:
the picture is made on the trader's own device. */

export interface CertificateArt {
  brand: string;
  kicker: string; // "Funded trader certificate"
  presented: string; // "This certifies that"
  holder: string;
  statement: string; // plain text
  facts: [label: string, value: string][];
  check: string | null; // "Check at https://... · Code ..."
  note: string;
  qrSvg: string | null; // the QR code's SVG text, from the API
}

export const WIDTH = 1600;
export const HEIGHT = 1130;

/** Text safe inside SVG. */
export function escapeXml(text: string): string {
  return text.replace(/[<>&"']/g, (c) => ({ "<": "&lt;", ">": "&gt;", "&": "&amp;", '"': "&quot;", "'": "&apos;" })[c] ?? c);
}

/** The certificate as a self-contained SVG document. */
export function certificateSvg(a: CertificateArt): string {
  const ink = "#0f2b33";
  const pip = "#f2a93b";
  // an SVG drawn as an image cannot load the page's web font: the device's
  // own sans-serif stands in unless Inter is installed (AC30: no other vendor's font named)
  const font = "'Inter Variable', Inter, sans-serif";
  const centre = WIDTH / 2;
  const facts = a.facts
    .map(([label, value], i) => {
      const x = centre + (i - (a.facts.length - 1) / 2) * 360;
      return `<text x="${String(x)}" y="760" text-anchor="middle" font-size="22" fill="#5b6b70">${escapeXml(label)}</text><text x="${String(x)}" y="800" text-anchor="middle" font-size="30" font-weight="600" fill="${ink}">${escapeXml(value)}</text>`;
    })
    .join("");
  const qr = a.qrSvg === null ? "" : `<image x="120" y="860" width="160" height="160" href="data:image/svg+xml;base64,${toBase64(a.qrSvg)}"/>`;
  const check = a.check === null ? "" : `<text x="${a.qrSvg === null ? "120" : "310"}" y="950" font-size="22" fill="#5b6b70">${escapeXml(a.check)}</text>`;
  return [
    `<svg xmlns="http://www.w3.org/2000/svg" width="${String(WIDTH)}" height="${String(HEIGHT)}" viewBox="0 0 ${String(WIDTH)} ${String(HEIGHT)}" font-family="${font}">`,
    `<rect width="100%" height="100%" fill="#fbfaf6"/>`,
    `<rect x="40" y="40" width="${String(WIDTH - 80)}" height="${String(HEIGHT - 80)}" fill="none" stroke="${ink}" stroke-width="6"/>`,
    `<rect x="64" y="64" width="${String(WIDTH - 128)}" height="${String(HEIGHT - 128)}" fill="none" stroke="${pip}" stroke-width="2"/>`,
    `<text x="${String(centre)}" y="190" text-anchor="middle" font-size="44" font-weight="700" fill="${ink}">${escapeXml(a.brand)}</text>`,
    `<circle cx="${String(centre)}" cy="225" r="7" fill="${pip}"/>`,
    `<text x="${String(centre)}" y="320" text-anchor="middle" font-size="34" letter-spacing="4" fill="${pip}">${escapeXml(a.kicker.toUpperCase())}</text>`,
    `<text x="${String(centre)}" y="420" text-anchor="middle" font-size="30" fill="#5b6b70">${escapeXml(a.presented)}</text>`,
    `<text x="${String(centre)}" y="530" text-anchor="middle" font-size="84" font-weight="700" fill="${ink}">${escapeXml(a.holder)}</text>`,
    `<text x="${String(centre)}" y="630" text-anchor="middle" font-size="34" fill="${ink}">${escapeXml(a.statement)}</text>`,
    facts,
    qr,
    check,
    `<text x="${String(WIDTH - 120)}" y="1020" text-anchor="end" font-size="18" fill="#5b6b70">${escapeXml(a.note)}</text>`,
    `</svg>`,
  ].join("");
}

function toBase64(text: string): string {
  const bytes = new TextEncoder().encode(text);
  let binary = "";
  for (const b of bytes) binary += String.fromCharCode(b);
  return btoa(binary);
}

/** Draw the SVG on a canvas and save it as a PNG file named `name`. */
export async function downloadPng(svg: string, name: string): Promise<void> {
  const image = new Image();
  image.width = WIDTH;
  image.height = HEIGHT;
  const loaded = new Promise<void>((resolve, reject) => {
    image.onload = () => {
      resolve();
    };
    image.onerror = () => {
      reject(new Error("the certificate image could not be drawn"));
    };
  });
  image.src = `data:image/svg+xml;base64,${toBase64(svg)}`;
  await loaded;
  const canvas = document.createElement("canvas");
  canvas.width = WIDTH;
  canvas.height = HEIGHT;
  const context = canvas.getContext("2d");
  if (context === null) throw new Error("this browser cannot draw images");
  context.drawImage(image, 0, 0);
  const blob = await new Promise<Blob | null>((resolve) => {
    canvas.toBlob(resolve, "image/png");
  });
  if (blob === null) throw new Error("this browser cannot save images");
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}
