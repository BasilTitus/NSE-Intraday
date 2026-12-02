---
name: order-type-trigger-note
description: User once set a buy SL trigger below price on a short (meant as profit-take); it fired instantly. Spell out LIMIT vs SL trigger direction when they modify exits.
metadata:
  node_type: memory
  type: feedback
  originSessionId: 38941a78-7ef6-47f7-8539-b83fc3e913a1
  modified: 2026-11-27T08:32:47.345Z
---

On 2026-11-27 the user (short PFC) set a buy stop trigger at 327.15 while price was 327.35; it fired at once at market (327.35) instead of waiting for 327.15. They expected it to act like a limit.

**Why:** a buy SL/SL-M fires when price is at or above the trigger; a profit-take below price needs a LIMIT order.
**How to apply:** whenever the user moves a stop or target mid-trade, state the exact order type and side: for a short, LIMIT buy below price to take profit, SL-M buy trigger above price to trail. Reverse for longs. Remind them to cancel the leftover leg after any exit. Related: [[trading-web-app]].
