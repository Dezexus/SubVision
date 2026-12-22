/** Least recently used blob URLs. Dropped ones are revoked, or their images would stay in memory. */
export class BlobUrlCache {
  private urls = new Map<string, string>();
  private limit: number;

  constructor(limit: number) {
    this.limit = limit;
  }

  get(key: string): string | undefined {
    const url = this.urls.get(key);
    if (url !== undefined) {
      this.urls.delete(key);
      this.urls.set(key, url);
    }
    return url;
  }

  set(key: string, url: string): void {
    this.drop(key);
    while (this.urls.size >= this.limit) this.drop(this.urls.keys().next().value!);
    this.urls.set(key, url);
  }

  clear(): void {
    this.urls.forEach((url) => URL.revokeObjectURL(url));
    this.urls.clear();
  }

  private drop(key: string): void {
    const url = this.urls.get(key);
    if (url === undefined) return;
    URL.revokeObjectURL(url);
    this.urls.delete(key);
  }
}
