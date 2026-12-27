const listeners = new Set<() => void>();

export function subscribeThemeInputs(onChange: () => void): () => void {
  listeners.add(onChange);
  return () => {
    listeners.delete(onChange);
  };
}

export function notifyThemeInputs(): void {
  listeners.forEach((listener) => listener());
}
