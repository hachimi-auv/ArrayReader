// Local file/folder picker helpers (user-gesture only; no network).
// 本地文件/文件夹选择辅助；仅在用户点击后打开，不上传。
export interface PickFilesOptions {
  accept?: string;
  multiple?: boolean;
  directory?: boolean;
}

export function pickLocalFiles(options: PickFilesOptions = {}): Promise<File[]> {
  return new Promise((resolve) => {
    if (typeof document === 'undefined') {
      resolve([]);
      return;
    }
    const input = document.createElement('input');
    input.type = 'file';
    if (options.accept) input.accept = options.accept;
    if (options.multiple || options.directory) input.multiple = true;
    if (options.directory) {
      input.setAttribute('webkitdirectory', '');
      input.setAttribute('directory', '');
    }
    input.style.position = 'fixed';
    input.style.left = '-9999px';
    input.style.opacity = '0';
    document.body.appendChild(input);
    let settled = false;
    const finish = (files: File[]) => {
      if (settled) return;
      settled = true;
      input.remove();
      resolve(files);
    };
    input.addEventListener('change', () => {
      finish(Array.from(input.files ?? []));
    });
    input.addEventListener('cancel', () => finish([]));
    // Some browsers do not emit cancel; a focus fallback resolves empty after returning.
    window.addEventListener(
      'focus',
      () => {
        setTimeout(() => {
          if (!settled) finish(Array.from(input.files ?? []));
        }, 500);
      },
      { once: true }
    );
    input.click();
  });
}

export async function readFileBytes(file: File): Promise<Uint8Array> {
  return new Uint8Array(await file.arrayBuffer());
}
