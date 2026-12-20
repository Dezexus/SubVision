import { useQuery } from '@tanstack/react-query';
import { api } from '../../../shared/api';
import type { LibraryListing } from '../../../types';

/** Videos in the folder mounted on the server. */
export const useLibraryQuery = () =>
  useQuery<LibraryListing>({
    queryKey: ['videoLibrary'],
    queryFn: api.getLibrary,
    // The folder changes outside the app.
    staleTime: 0,
  });
