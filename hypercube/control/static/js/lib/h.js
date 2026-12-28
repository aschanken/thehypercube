// One import surface for Preact, htm and signals (vendored, resolved through the page's import map).
import { h, render, Fragment, createContext } from 'preact';
import htm from 'htm';
export * from 'preact/hooks';
export { signal, computed, effect, batch, useSignal, useComputed, useSignalEffect } from '@preact/signals';
export { h, render, Fragment, createContext };
export const html = htm.bind(h);
export const cx = (...a) => a.flat().filter(Boolean).join(' ');
export const reducedMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
