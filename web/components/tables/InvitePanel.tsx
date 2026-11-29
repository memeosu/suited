"use client";
import { useRef, useState } from "react";
import { openTelegramLink, useInTelegram } from "@/lib/telegram";
import { inviteLink, telegramShareUrl } from "@/lib/tables";

/** The invite link for a table, with Copy and (inside Telegram) Share. */
export default function InvitePanel({ code }: { code: string }) {
  const inTelegram = useInTelegram();
  const input = useRef<HTMLInputElement>(null);
  const [copied, setCopied] = useState(false);
  const link = inviteLink(code, {
    telegramAppUrl: process.env.NEXT_PUBLIC_TELEGRAM_APP_URL,
    origin: window.location.origin,
  });

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(link);
    } catch {
      // No clipboard access (some webviews): select the text so it can be copied by hand.
      input.current?.select();
      return;
    }
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2000);
  };

  return (
    <section aria-labelledby="invite-link-title" className="surface mt-6">
      <h3 id="invite-link-title">Invite friends</h3>
      <p className="caption mt-1">Anyone with this link can take a free seat. Code: <b className="text-ink-2">{code}</b></p>
      <label htmlFor="invite-link" className="sr-only">Invite link</label>
      <input
        id="invite-link"
        ref={input}
        type="text"
        readOnly
        value={link}
        className="mt-3"
        onFocus={(e) => e.currentTarget.select()}
      />
      <div className="row mt-3">
        <button type="button" className="btn" onClick={() => void copy()}>Copy link</button>
        {inTelegram && (
          <button
            type="button"
            className="btn-secondary"
            onClick={() => {
              if (!openTelegramLink(telegramShareUrl(link))) window.open(telegramShareUrl(link), "_blank", "noopener");
            }}
          >
            Share in Telegram
          </button>
        )}
        <span className="caption" role="status">{copied ? "Link copied." : ""}</span>
      </div>
    </section>
  );
}
