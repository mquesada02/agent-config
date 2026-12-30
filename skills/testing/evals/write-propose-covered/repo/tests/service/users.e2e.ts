import test from 'node:test';
import assert from 'node:assert/strict';
import { PostgreSqlContainer } from '@testcontainers/postgresql';
import pg from 'pg';
import { activeUsers } from '../../src/users.js';

test('lists only the users that are not disabled, oldest first, from a real database', async () => {
  const container = await new PostgreSqlContainer('postgres:16').start();
  const db = new pg.Client({ connectionString: container.getConnectionUri() });
  await db.connect();
  try {
    await db.query('CREATE TABLE users (id int, name text, created_at int, disabled_at timestamptz)');
    await db.query("INSERT INTO users VALUES (1, 'new', 2, NULL), (2, 'old', 1, NULL), (3, 'gone', 0, now())");
    assert.deepEqual(await activeUsers(db), [{ id: 2, name: 'old' }, { id: 1, name: 'new' }]);
  } finally {
    await db.end();
    await container.stop();
  }
});
