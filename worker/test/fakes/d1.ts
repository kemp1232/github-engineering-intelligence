// In-memory D1 binding that records every prepared statement and its bound values.

export interface RecordedQuery { sql: string; params: unknown[]; method: string }

export class FakeD1Database {
  readonly queries: RecordedQuery[] = [];
  rows: Record<string, unknown>[] = [];
  error: Error | null = null;

  prepare(sql: string): FakeStatement {
    return new FakeStatement(this, sql, []);
  }

  async batch(): Promise<never> {
    throw new Error('fake D1: batch is not used by the Worker');
  }

  async exec(): Promise<never> {
    throw new Error('fake D1: exec is not used by the Worker');
  }

  asBinding(): D1Database {
    return this as unknown as D1Database;
  }
}

class FakeStatement {
  constructor(private readonly db: FakeD1Database, private readonly sql: string, private readonly params: unknown[]) {}

  bind(...values: unknown[]): FakeStatement {
    return new FakeStatement(this.db, this.sql, values);
  }

  private record(method: string): void {
    this.db.queries.push({ sql: this.sql, params: this.params, method });
    if (this.db.error !== null) throw this.db.error;
  }

  async all<T>(): Promise<{ results: T[]; success: true; meta: Record<string, unknown> }> {
    this.record('all');
    const limit = typeof this.params[0] === 'number' ? this.params[0] : this.db.rows.length;
    return { results: this.db.rows.slice(0, limit) as T[], success: true, meta: {} };
  }

  async first<T>(): Promise<T | null> {
    this.record('first');
    return (this.db.rows[0] as T | undefined) ?? null;
  }

  async run(): Promise<never> {
    this.record('run');
    throw new Error('fake D1: run (writes) must not be used by the Worker');
  }

  async raw(): Promise<never> {
    this.record('raw');
    throw new Error('fake D1: raw is not used by the Worker');
  }
}
