import { API_BASE } from '../api/config';

function clickLink(href: string, filename: string): void {
  const link = document.createElement('a');
  link.href = href;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
}

/** Trigger browser download for an API-relative or absolute URL. */
export function downloadFile(url: string, filename: string): void {
  clickLink(url.startsWith('http') ? url : `${API_BASE}${url}`, filename);
}

/** Download a text as a UTF-8 file. The byte order mark tells players the encoding. */
export function downloadText(text: string, filename: string): void {
  const url = URL.createObjectURL(new Blob(['\uFEFF', text], { type: 'text/plain;charset=utf-8' }));
  clickLink(url, filename);
  URL.revokeObjectURL(url);
}
