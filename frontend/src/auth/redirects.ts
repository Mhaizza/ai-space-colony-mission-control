const DEFAULT_SIGN_IN_REDIRECT = "/onboarding";
const SIGN_IN_PATH = "/sign-in";
// Used only during server rendering, where no window origin exists. Any
// redirect that resolves to another origin is still rejected.
const SERVER_PARSE_ORIGIN = "http://localhost";

export function isSignInPath(pathname: string): boolean {
  return pathname === SIGN_IN_PATH || pathname.startsWith(`${SIGN_IN_PATH}/`);
}

/**
 * Turn an untrusted `redirect_url` value into a same-origin path.
 *
 * The value is parsed with the same URL rules browsers use, so inputs such as
 * `/\evil.example` or `/\t/evil.example` (which browsers read as another host)
 * are rejected instead of being passed through. Redirects back to the sign-in
 * page are rejected too, so a finished sign-in can't loop.
 */
export function resolveSafeRedirectPath(
  rawRedirect: string | null | undefined,
  fallback: string,
): string {
  if (!rawRedirect) return fallback;

  const origin =
    typeof window === "undefined"
      ? SERVER_PARSE_ORIGIN
      : window.location.origin;

  let parsed: URL;
  try {
    parsed = new URL(rawRedirect, origin);
  } catch {
    return fallback;
  }

  if (parsed.origin !== origin) return fallback;
  if (isSignInPath(parsed.pathname)) return fallback;

  const destination = `${parsed.pathname}${parsed.search}${parsed.hash}`;

  // Dot segments can collapse into a path such as "//evil.example", which a
  // browser reads as another host once the origin is dropped. Reject any
  // protocol-relative result, then re-resolve the path we hand back and
  // require it to stay on the validated origin.
  if (destination.startsWith("//")) return fallback;
  try {
    if (new URL(destination, origin).origin !== origin) return fallback;
  } catch {
    return fallback;
  }

  return destination;
}

export function resolveSignInRedirectUrl(rawRedirect: string | null): string {
  const fallback =
    process.env.NEXT_PUBLIC_CLERK_SIGN_IN_FALLBACK_REDIRECT_URL ??
    DEFAULT_SIGN_IN_REDIRECT;

  return resolveSafeRedirectPath(rawRedirect, fallback);
}
