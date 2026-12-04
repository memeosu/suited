# Poker Odds Lab demo: rehearsal notes

The demo is a 27.5-second film made with Remotion (project in `demo-video/`). It wraps a 13.5-second Stageshow loop in titles about the tech. These notes cover the loop.

## Files

- `poker-odds-lab-demo.mp4`: the film, 1920 × 1080, no sound.
- `poker-odds-lab-poster.png`: a still from the coach chapter, for a thumbnail.
- The loop on its own is `demo-video/public/demo.mp4` (1820 × 1200, 30 fps), the film's source. Its old GIF and posters are in `demo-video/old-loop/`.
- `stage/index.tsx` and `stage/lab.css`: the scene's source. It imports the Stageshow kit from `../../kit`. The working copy is in `.claude/skills/stageshow/examples/poker-odds-lab/`, where `npm run dev` previews it at `?capture=poker-odds-lab`.

## The story

The scene is a device pair:

- **Laptop:** the Odds page (one of the study tools), showing a hand-chart range and the equity result.
- **Phone:** straddles the laptop's edge and carries the story.

The beats are:

1. **The table.** Friday game with Ana, Ben and Cleo. Ben bets 600 into a pot of 1,800, and the violet timer ring drains around your avatar.
2. **The fold.** You fold A♠ K♦.
3. **The coach.** The hand coach sheet rises over the table. You tap the suggested question, "Should I have called the 600 bet on the turn?"
4. **The answer.** After "Thinking", the answer streams in with citation 1. Then "From the engine: 10.8%" and the source, "Equity and pot odds", arrive. The answer holds for two seconds.
5. **The loop.** You tap "Deal next hand". The sheet lowers over a fresh deal, which is the visible cause of the loop.

The numbers are the engine's real output for the made-up hand, the same as the Coach page example:

- A♠ K♦ against AQ, KQ, QJ, QQ, JJ, 99 and T8 on Q♥ J♦ 4♠ 9♣ wins 10.8%.
- Calling 600 to win 1,800 needs 25%.

The laptop shows that same hand, so the coach's figure and the study tool's figure agree.

## Starting points

- **Gold examples copied:**
  - `device-pair` for the layout;
  - `ai-chat` for question, Thinking, streamed answer, then sources last;
  - `phone-touch` for the phone, the touch cursor and the iOS sheet curve.
- **What changed from them:** the Night Session tokens from `DESIGN.md`, the app's own cards, avatars, white and grey pills, coach mark, violet question bubble, citation pill and "From the engine" block, and the real product name and URL.

## Checked

- **Wide (910 × 600):** `film.mjs --gate` over a full loop and into the next ends with `rehearsal passed`.
- **Phone width (390, compact 358 × 560):** `--gate` passes.
- **Every beat:** filmed with `--states`.
- **Reduced motion:** filmed with `--reduced`. It shows the poster, the coach answer complete.

Candidates left by intent:

- A one-frame width change on Fold and on the suggestion chip. This is their 0.97 press scale, caught between samples.
- A short dip in visible elements while the new hand is dealt. The cards deal in 60 ms apart.

## Not checked

- Playback in a real page host at its real width. Only the playground capture route was filmed.
- Touch on a real device.
- Safari.
- The GIF's 160-colour palette on the violet gradient. It looked fine at a glance but was not inspected frame by frame.
- The fresh-eye review in `references/review.md`.
