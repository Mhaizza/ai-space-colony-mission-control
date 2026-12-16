import { afterEach, describe, expect, it, vi } from "vitest";

import {
  isSignInPath,
  resolveSafeRedirectPath,
  resolveSignInRedirectUrl,
} from "@/auth/redirects";

describe("resolveSignInRedirectUrl", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("uses env fallback when redirect is missing", () => {
    vi.stubEnv("NEXT_PUBLIC_CLERK_SIGN_IN_FALLBACK_REDIRECT_URL", "/boards");

    expect(resolveSignInRedirectUrl(null)).toBe("/boards");
  });

  it("defaults to /onboarding when no env fallback is set", () => {
    expect(resolveSignInRedirectUrl(null)).toBe("/onboarding");
  });

  it("allows safe relative paths", () => {
    expect(resolveSignInRedirectUrl("/dashboard?tab=ops#queue")).toBe(
      "/dashboard?tab=ops#queue",
    );
  });

  it("rejects protocol-relative urls", () => {
    vi.stubEnv("NEXT_PUBLIC_CLERK_SIGN_IN_FALLBACK_REDIRECT_URL", "/activity");

    expect(resolveSignInRedirectUrl("//evil.example.com/path")).toBe(
      "/activity",
    );
  });

  it("rejects external absolute urls", () => {
    vi.stubEnv("NEXT_PUBLIC_CLERK_SIGN_IN_FALLBACK_REDIRECT_URL", "/activity");

    expect(resolveSignInRedirectUrl("https://evil.example.com/steal")).toBe(
      "/activity",
    );
  });

  it("accepts same-origin absolute urls and normalizes to path", () => {
    const url = `${window.location.origin}/boards/new?src=invite#top`;
    expect(resolveSignInRedirectUrl(url)).toBe("/boards/new?src=invite#top");
  });

  it.each([
    ["backslash host", "/\\evil.example"],
    ["backslash host with path", "/\\evil.example/steal?x=1"],
    ["tab before host", "/\t/evil.example"],
    ["newline before host", "/\n/evil.example"],
    ["dot segment before host", "/.//evil.example/steal"],
    ["parent segment before host", "/a/..//evil.example"],
    ["dot segment before backslash host", "/./\\evil.example"],
    ["dot segment before empty host", "/.///"],
    ["dot segment before invalid host", "/.//["],
    ["javascript scheme", "javascript:alert(1)"],
    ["sign-in page", "/sign-in"],
    ["sign-in sub page", "/sign-in/factor-one"],
  ])("rejects %s", (_label, rawRedirect) => {
    vi.stubEnv("NEXT_PUBLIC_CLERK_SIGN_IN_FALLBACK_REDIRECT_URL", "/activity");

    expect(resolveSignInRedirectUrl(rawRedirect)).toBe("/activity");
  });
});

describe("resolveSafeRedirectPath", () => {
  it("returns the fallback when the redirect is missing or empty", () => {
    expect(resolveSafeRedirectPath(null, "/mission")).toBe("/mission");
    expect(resolveSafeRedirectPath("", "/mission")).toBe("/mission");
  });

  it("keeps a same-origin path with its query and hash", () => {
    expect(resolveSafeRedirectPath("/boards?tab=ops#queue", "/mission")).toBe(
      "/boards?tab=ops#queue",
    );
  });

  it("never returns a path that a browser would read as another host", () => {
    const result = resolveSafeRedirectPath("/\\evil.example", "/mission");
    expect(result).toBe("/mission");
  });
});

describe("isSignInPath", () => {
  it.each([
    ["/sign-in", true],
    ["/sign-in/", true],
    ["/sign-in/factor-one", true],
    ["/sign-ins", false],
    ["/mission", false],
  ])("treats %s as sign-in: %s", (pathname, expected) => {
    expect(isSignInPath(pathname)).toBe(expected);
  });
});
