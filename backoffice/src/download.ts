/** Saves bytes as a download, never opened in the page (audit L32). The
link is put in the page before its click and taken out after, since some
browsers ignore a click on a link that is not in the page, and the file's
address is let go only a minute later: letting it go at once can cancel a
download the browser has not started yet. */
export function downloadBlob(blob: Blob, name: string, later: (release: () => void) => void = (release) => setTimeout(release, 60_000)): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.style.display = "none";
  document.body.appendChild(link);
  try {
    link.click();
  } finally {
    link.remove();
    later(() => {
      URL.revokeObjectURL(url);
    });
  }
}

/** A CSV text saved as a download. */
export function downloadCsv(csv: string, name: string): void {
  downloadBlob(new Blob([csv], { type: "text/csv;charset=utf-8" }), name);
}
