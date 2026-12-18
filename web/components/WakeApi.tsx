"use client";

import { useEffect } from "react";
import { API_URL } from "@/lib/api";

/** Pings the API once when the site opens, so a sleeping free-tier server is awake by the first click. */
export default function WakeApi() {
  useEffect(() => {
    if (!API_URL) return;
    fetch(new URL("/health", API_URL), { cache: "no-store", mode: "no-cors" }).catch(() => {});
  }, []);
  return null;
}
