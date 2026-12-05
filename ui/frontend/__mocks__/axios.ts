import { vi } from 'vitest';

// The axios stand-in every test gets (src/setupTests.ts). Each request method
// is a mock function: a test sets what it returns, and checks how it was
// called.
const makeFn = () => vi.fn();

// Mirrors axios's cancellation contract: a request aborted through its
// AbortSignal rejects with an error carrying `__CANCEL__`, which
// `axios.isCancel` recognises.
class CanceledError extends Error {
  __CANCEL__ = true;

  constructor(message = 'canceled') {
    super(message);
    this.name = 'CanceledError';
  }
}

const axiosMock = {
  get: makeFn(),
  put: makeFn(),
  post: makeFn(),
  patch: makeFn(),
  delete: makeFn(),
  defaults: {
    withCredentials: false,
    headers: { common: {}, get: {}, post: {}, put: {}, patch: {}, delete: {} },
  },
  interceptors: {
    request: { use: makeFn(), eject: makeFn() },
    response: { use: makeFn(), eject: makeFn() },
  },
  create: () => axiosMock,
  isAxiosError: () => false,
  isCancel: (value: unknown) =>
    !!value && (value as { __CANCEL__?: boolean }).__CANCEL__ === true,
  CanceledError,
};

export default axiosMock;
