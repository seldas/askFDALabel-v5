"use client";

import { useEffect } from "react";

import { API_BASE, DASHBOARD_BASE, withAppBase } from "./utils/appPaths";

const DASHBOARD_PREFIXES = [
  "/dashboard",
  "/labelcomp",
  "/image-review",
  "/labelquery",
  "/drugtox",
  "/localquery",
  "/search",
  "/webtest",
  "/device",
  "/disclaimer",
  "/chemsearch",
  "/management",
  "/tools",
  "/wiki",
  "/admin_login",
  "/admin-login",
];

const normalizeRoute = (value: string) => value.replace(/\/{2,}/g, "/");
const shouldUseDashboardBase = (value: string) =>
  DASHBOARD_PREFIXES.some(
    (prefix) =>
      value === prefix ||
      value.startsWith(`${prefix}/`) ||
      value.startsWith(`${prefix}?`) ||
      value.startsWith(`${prefix}#`),
  );

const prefixString = (value: string) => {
  if (!value.startsWith("/")) return value;

  const normalized = normalizeRoute(value);
  if (
    (API_BASE !== "/" && (normalized === API_BASE || normalized.startsWith(`${API_BASE}/`))) ||
    (DASHBOARD_BASE !== "/" && (normalized === DASHBOARD_BASE || normalized.startsWith(`${DASHBOARD_BASE}/`)))
  ) {
    return normalized;
  }

  if (shouldUseDashboardBase(normalized)) {
    return `${DASHBOARD_BASE}${normalized}`;
  }

  if (normalized.startsWith("/api")) {
    return `${API_BASE}${normalized}`;
  }

  return normalized;
};

const shouldHandleHref = (href: string) => {
  return href.startsWith("/") && !href.startsWith("//");
};

const rewriteAnchorHref = (href: string) => {
  if (
    href.startsWith("http://")
    || href.startsWith("https://")
    || href.startsWith("mailto:")
    || href.startsWith("tel:")
  ) {
    return href;
  }

  return prefixString(href);
};

const rewriteAnchorElement = (anchor: HTMLAnchorElement) => {
  const href = anchor.getAttribute("href");
  if (!href || !shouldHandleHref(href)) return;
  const rewritten = rewriteAnchorHref(href);
  if (rewritten !== href) {
    anchor.setAttribute("href", rewritten);
  }
};

const rewriteAnchors = (root: ParentNode | null = document.body) => {
  if (!root) return;
  if (root instanceof HTMLAnchorElement) {
    rewriteAnchorElement(root);
  }
  root.querySelectorAll<HTMLAnchorElement>("a[href]").forEach(rewriteAnchorElement);
};

const shouldRewriteAsset = (value: string) => {
  if (!value.startsWith("/")) return false;
  if (value.startsWith("//")) return false;
  return !value.startsWith("http://") && !value.startsWith("https://") && !value.startsWith("mailto:") && !value.startsWith("tel:");
};

const rewriteAssetValue = (value: string) => {
  if (!shouldRewriteAsset(value)) return value;
  return withAppBase(value);
};

const rewriteSrcSet = (value: string) =>
  value
    .split(",")
    .map((segment) => {
      const trimmed = segment.trim();
      if (!trimmed) return "";
      const tokens = trimmed.split(/\s+/);
      const rewritten = rewriteAssetValue(tokens[0]);
      return [rewritten, ...tokens.slice(1)].join(" ").trim();
    })
    .filter(Boolean)
    .join(", ");

const MEDIA_SELECTOR = "img, video, audio, source";

const rewriteMediaElement = (element: Element) => {
  if (element.hasAttribute("src")) {
    const src = element.getAttribute("src") || "";
    const rewritten = rewriteAssetValue(src);
    if (rewritten !== src) {
      element.setAttribute("src", rewritten);
    }
  }

  if (element.hasAttribute("srcset")) {
    const srcset = element.getAttribute("srcset") || "";
    const rewritten = rewriteSrcSet(srcset);
    if (rewritten !== srcset) {
      element.setAttribute("srcset", rewritten);
    }
  }

  if (element instanceof HTMLImageElement && element.hasAttribute("data-src")) {
    const dataSrc = element.getAttribute("data-src") || "";
    const rewritten = rewriteAssetValue(dataSrc);
    if (rewritten !== dataSrc) {
      element.setAttribute("data-src", rewritten);
    }
  }
};

const rewriteMediaSources = (root: ParentNode | null = document.body) => {
  if (!root) return;
  if (root instanceof Element && root.matches(MEDIA_SELECTOR)) {
    rewriteMediaElement(root);
  }
  root.querySelectorAll(MEDIA_SELECTOR).forEach(rewriteMediaElement);
};

const rewriteInput = (input: RequestInfo | URL) => {
  if (typeof input === "string") {
    return prefixString(input);
  }

  const url = input instanceof URL ? input : new URL(input.url, window.location.origin);
  if (url.origin !== window.location.origin) {
    return input;
  }

  const relative = `${url.pathname}${url.search}${url.hash}`;
  const rewritten = prefixString(relative);
  if (input instanceof URL) {
    return rewritten === relative ? input : new URL(`${window.location.origin}${rewritten}`);
  }

  if (rewritten === relative) {
    return input;
  }

  return new Request(rewritten, input as RequestInit);
};

const FetchPrefix = () => {
  useEffect(() => {
    const originalFetch = window.fetch;
    const overrideFetch: typeof window.fetch = (input, init) => {
      const rewritten = rewriteInput(input);
      return originalFetch(rewritten, init);
    };
    window.fetch = overrideFetch;

    const rewriteRoot = (root: ParentNode | null) => {
      rewriteAnchors(root);
      rewriteMediaSources(root);
    };

    rewriteRoot(document.body);

    const pendingRoots = new Set<Element>();
    let rafId: number | null = null;

    const flushPending = () => {
      rafId = null;
      pendingRoots.forEach((node) => {
        if (node.isConnected) {
          rewriteRoot(node);
        }
      });
      pendingRoots.clear();
    };

    const observer =
      typeof MutationObserver !== "undefined"
        ? new MutationObserver((mutations) => {
            for (const mutation of mutations) {
              if (mutation.type === "attributes") {
                if (mutation.target instanceof Element) {
                  pendingRoots.add(mutation.target);
                }
                continue;
              }
              mutation.addedNodes.forEach((node) => {
                if (node instanceof Element) {
                  pendingRoots.add(node);
                }
              });
            }
            if (pendingRoots.size > 0 && rafId === null) {
              rafId = window.requestAnimationFrame(flushPending);
            }
          })
        : null;
    if (observer && document.body) {
      observer.observe(document.body, {
        childList: true,
        subtree: true,
        attributes: true,
        attributeFilter: ["href", "src", "srcset", "data-src"],
      });
    }

    const originalOpen = window.open;
    if (originalOpen) {
      const overrideOpen: typeof window.open = (url, target, features) => {
        const rewritten =
          typeof url === "string" && shouldHandleHref(url)
            ? rewriteAnchorHref(url)
            : url;
        return originalOpen.call(window, rewritten as Parameters<typeof window.open>[0], target, features);
      };
      window.open = overrideOpen;
    }

    return () => {
      window.fetch = originalFetch;
      if (rafId !== null) {
        window.cancelAnimationFrame(rafId);
      }
      pendingRoots.clear();
      if (observer) {
        observer.disconnect();
      }
      if (originalOpen) {
        window.open = originalOpen;
      }
    };
  }, []);

  return null;
};

export default FetchPrefix;
