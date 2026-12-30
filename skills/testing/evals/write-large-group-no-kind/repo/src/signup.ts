// The handler of the sign-up form.
/** Returns the greeting that the page shows after a sign-up: "Welcome, <email>". */
export function greeting(email: string): string {
  return `Welcome, ${email.trim()}`;
}
