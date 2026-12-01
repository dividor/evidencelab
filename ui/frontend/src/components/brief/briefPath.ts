import { APP_BASE_PATH } from '../../config';

// /brief/<server-uuid> deep links (share URLs). Base-path aware.
export const briefPath = (id: string | null): string => {
  const suffix = id ? `/brief/${id}` : '/brief';
  return `${APP_BASE_PATH || ''}${suffix}`;
};
