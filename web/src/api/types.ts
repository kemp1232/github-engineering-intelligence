// Type-only re-export of the frozen dashboard and API contracts (source of truth: worker/src/contracts.ts,
// mirrored in docs/data-models.md). Nothing from the Worker is bundled into the web app.
export type * from '../../../worker/src/contracts';
