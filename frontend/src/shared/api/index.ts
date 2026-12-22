import { videoApi } from './video';
import { processApi } from './process';
import { API_BASE, getWsBase } from './config';

export { API_BASE, getWsBase };

export const api = {
  ...videoApi,
  ...processApi,
};