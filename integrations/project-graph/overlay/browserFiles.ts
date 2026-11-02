/** Browser file pick/download helpers, kept apart from browserFileCommands so the canvas
 * starts without its SVG export stack (react-dom/server), which loads on first import/export. */
/** User-selected files only; browser commands never manufacture desktop paths. */
export function pickFiles(accept: string, multiple = true): Promise<File[]> {
  return new Promise(resolve => {
    const input = document.createElement('input');
    input.type = 'file'; input.accept = accept; input.multiple = multiple;
    input.hidden = true; document.body.append(input);
    const finish = (files: File[]) => { input.remove(); resolve(files); };
    input.onchange = () => finish(Array.from(input.files ?? []));
    input.oncancel = () => finish([]);
    input.click();
  });
}
export function downloadBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob), link = document.createElement('a');
  link.href = url; link.download = name.replace(/[\\/:*?"<>|]/g, '_'); link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}
