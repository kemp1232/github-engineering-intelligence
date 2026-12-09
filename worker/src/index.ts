import { createHandler } from './router';

// One handler per isolate, so pointer, manifest and object caches are shared across requests.
const handle = createHandler();

export default {
  fetch(request, env): Promise<Response> {
    return handle(request, env);
  },
} satisfies ExportedHandler<Env>;
