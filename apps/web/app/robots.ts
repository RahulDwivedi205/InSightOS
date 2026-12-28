import type { MetadataRoute } from "next";

// Marketing pages may be indexed; the signed-in app and one-time email links may not.
export default function robots(): MetadataRoute.Robots {
  return {
    rules: {
      userAgent: "*",
      allow: "/",
      disallow: [
        "/dashboard", "/analyst", "/forecasts", "/alerts", "/data", "/settings", "/onboarding",
        "/reset-password", "/verify-email",
      ],
    },
  };
}
