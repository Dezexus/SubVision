import { afterEach, expect, it, vi } from 'vitest';
import { BlobUrlCache } from './blobUrlCache';

afterEach(() => vi.restoreAllMocks());

it('drops and revokes the URL that was used least recently', () => {
  const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});
  const cache = new BlobUrlCache(2);
  cache.set('a', 'blob:a');
  cache.set('b', 'blob:b');
  expect(cache.get('a')).toBe('blob:a');
  cache.set('c', 'blob:c');

  expect(cache.get('b')).toBeUndefined();
  expect([cache.get('a'), cache.get('c')]).toEqual(['blob:a', 'blob:c']);
  expect(revoke.mock.calls).toEqual([['blob:b']]);

  cache.clear();
  expect(revoke).toHaveBeenCalledTimes(3);
  expect(cache.get('a')).toBeUndefined();
});
