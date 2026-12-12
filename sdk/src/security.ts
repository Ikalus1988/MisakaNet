// SPDX-License-Identifier: MIT
/**
 * Simple non‑reentrant decorator for async methods.
 * Uses a per‑instance lock stored on the function's `__lock` symbol.
 */
export function NON_REENTRANT(_: any, __: string, descriptor: PropertyDescriptor) {
  const originalMethod = descriptor.value;
  const lockSymbol = Symbol("__reentrancyLock");

  descriptor.value = async function (...args: any[]) {
    if ((this as any)[lockSymbol]) {
      throw new Error("Reentrancy detected");
    }
    (this as any)[lockSymbol] = true;
    try {
      return await originalMethod.apply(this, args);
    } finally {
      (this as any)[lockSymbol] = false;
    }
  };
  return descriptor;
}
