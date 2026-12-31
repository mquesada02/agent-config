/**
 * The active users of the database, oldest first. A user is active when `disabled_at` is null.
 * @param {{ query: (sql: string) => Promise<{ rows: object[] }> }} db
 */
export async function activeUsers(db) {
  const result = await db.query('SELECT id, name FROM users WHERE disabled_at IS NULL ORDER BY created_at');
  return result.rows;
}
