// Minimal declarations for the Node APIs used by test fixtures. @types/node is not loaded in
// tsconfig because its globals clash with the Workers runtime types from `wrangler types`.
interface ImportMeta {
  readonly url: string;
}

declare module 'node:fs/promises' {
  export function readFile(path: string | URL): Promise<Uint8Array>;
  export function readdir(path: string | URL, options: { recursive: true }): Promise<string[]>;
}
