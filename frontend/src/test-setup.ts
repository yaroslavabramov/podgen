import { afterEach, vi } from 'vitest';
import { cleanup, configure } from '@testing-library/react';

// Allow asynchronous renders on a busy runner without adding a fixed sleep.
configure({ asyncUtilTimeout: 3000 });

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
  window.location.hash = '';
});
HTMLDialogElement.prototype.showModal = function () {
  this.setAttribute('open', '');
};
HTMLDialogElement.prototype.close = function () {
  this.removeAttribute('open');
};

window.scrollTo = vi.fn();
