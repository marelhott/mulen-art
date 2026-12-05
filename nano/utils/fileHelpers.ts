import type React from 'react';

export type ImageSlot = {
  file: File;
  dataUrl: string;
};

export type OutputItem = {
  id: string;
  url?: string;
  status: 'idle' | 'pending' | 'running' | 'retrying' | 'success' | 'error';
  error?: string;
  attempt?: number;
};

export function getDataUrlMime(dataUrl: string): string {
  const header = dataUrl.split(',')[0] || '';
  const m = header.match(/data:(.*?);base64/);
  return m?.[1] || 'image/jpeg';
}

export function downloadDataUrl(dataUrl: string, filename: string) {
  const a = document.createElement('a');
  a.href = dataUrl;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
}

export async function fileToDataUrl(file: File): Promise<string> {
  return await new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result));
    r.onerror = () => reject(new Error('Nepodařilo se načíst soubor.'));
    r.readAsDataURL(file);
  });
}

export async function resolveDropToFile(e: React.DragEvent): Promise<File | null> {
  const internal = e.dataTransfer.getData('application/x-mulen-image');
  if (internal) {
    const parsed = JSON.parse(internal) as { url: string; fileName?: string; fileType?: string };
    if (parsed?.url) {
      const resp = await fetch(parsed.url);
      if (!resp.ok) {
        throw new Error('Nepodařilo se stáhnout obrázek z interního odkazu.');
      }
      const blob = await resp.blob();
      if (!(blob.type || '').startsWith('image/')) {
        throw new Error('Interní odkaz nevrátil obrázek.');
      }
      return new File([blob], parsed.fileName || 'image.jpg', { type: parsed.fileType || blob.type || 'image/jpeg' });
    }
  }

  const files = Array.from(e.dataTransfer.files as FileList).filter((f) => f.type.startsWith('image/'));
  if (files.length > 0) return files[0];

  const url = e.dataTransfer.getData('text/uri-list') || e.dataTransfer.getData('text/plain');
  if (url) {
    const resp = await fetch(url);
    if (!resp.ok) {
      throw new Error('Nepodařilo se stáhnout obrázek z URL.');
    }
    const blob = await resp.blob();
    if (!(blob.type || '').startsWith('image/')) {
      throw new Error('URL neobsahuje obrázek.');
    }
    return new File([blob], 'image.jpg', { type: blob.type || 'image/jpeg' });
  }

  return null;
}
